from collections import deque
import sys
import threading
import time
from datetime import datetime
from typing import Callable

import cv2
import numpy as np

from app.config import CLIPS_DIR, SNAPSHOTS_DIR, settings
from app.database import list_cameras, log_security_event, update_event_clip
from app.detector import SecurityVisionEngine
from app.hud_renderer import render_tactical_hud


def _parse_source(raw: str):
    s = str(raw).strip()
    return int(s) if s.isdigit() else s


def _is_armed_now(schedule: dict) -> bool:
    """
    Kiem tra lich truc bao ve (Armed Schedule).
    Neu khong bat `enabled` thi mac dinh giam sat 24/7.
    """
    if not schedule or not schedule.get("enabled"):
        return True
    now = datetime.now()
    days = schedule.get("days", [0, 1, 2, 3, 4, 5, 6])
    if now.weekday() not in days:
        return False
    start_str = schedule.get("start", "00:00")
    end_str = schedule.get("end", "23:59")
    cur_hm = now.strftime("%H:%M")
    if start_str <= end_str:
        return start_str <= cur_hm <= end_str
    # Qua dem (vi du 18:00 -> 07:30)
    return cur_hm >= start_str or cur_hm <= end_str


class CameraWorker:
    def __init__(
        self,
        cam_cfg: dict,
        vision_engine: SecurityVisionEngine,
        on_event: Callable[[dict], None] | None = None,
    ):
        self.cam_cfg = cam_cfg
        self.camera_id = cam_cfg["id"]
        self.vision_engine = vision_engine
        self.on_event = on_event

        self.cap = None
        self.running = True
        self.connected = False
        self.raw_frame = None
        self.hud_frame = None
        self.fps = 0.0
        self.hud_enabled = True
        self.snooze_until = 0.0

        self.lock = threading.Lock()
        self.last_alert_by_track: dict[int, float] = {}
        self.last_known_log_by_name: dict[str, float] = {}
        self.alert_streak: dict[int, int] = {}
        # Best-Shot Selection: track_id -> (quality_score, rendered_hud, face_crop)
        self.best_shot_by_track: dict[int, tuple[float, np.ndarray, np.ndarray]] = {}
        # Pre-roll ring buffer (640x360 ~ 4-5s) + Tamper detection state
        self._ring_buffer: deque = deque(maxlen=40)
        self._ever_connected = False
        self._disconnect_since = 0.0
        self._occluded_since = 0.0
        self._last_tamper_alert = 0.0
        self._last_alert_ts = 0.0

        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    @property
    def name(self) -> str:
        return self.cam_cfg["name"]

    @property
    def roi_polygon(self) -> list[list[float]]:
        return self.cam_cfg.get("roi_polygon") or []

    def is_snoozed(self) -> bool:
        return time.time() < self.snooze_until

    def snooze(self, minutes: int = 15):
        self.snooze_until = time.time() + max(1, minutes) * 60

    def clear_snooze(self):
        self.snooze_until = 0.0

    def update_config(self, cam_cfg: dict):
        old_src = self.cam_cfg.get("sub_source") or self.cam_cfg.get("source")
        self.cam_cfg = cam_cfg
        new_src = cam_cfg.get("sub_source") or cam_cfg.get("source")
        if str(old_src) != str(new_src):
            self.restart()

    def _open_camera(self):
        if self.cap is not None:
            try:
                self.cap.release()
            except Exception:
                pass
            self.cap = None

        src_raw = self.cam_cfg.get("sub_source") or self.cam_cfg.get("source")
        src = _parse_source(src_raw)
        try:
            if isinstance(src, int) and sys.platform == "win32":
                self.cap = cv2.VideoCapture(src, cv2.CAP_DSHOW)
            else:
                self.cap = cv2.VideoCapture(src)
            self.connected = bool(self.cap and self.cap.isOpened())
        except Exception:
            self.connected = False

    def restart(self):
        with self.lock:
            self._open_camera()

    def stop(self):
        self.running = False
        with self.lock:
            if self.cap is not None:
                try:
                    self.cap.release()
                except Exception:
                    pass
                self.cap = None

    def _make_placeholder_frame(self) -> np.ndarray:
        canvas = np.zeros((540, 960, 3), dtype=np.uint8)
        canvas[:] = (15, 23, 42)
        cv2.rectangle(canvas, (20, 20), (940, 520), (51, 65, 85), 1)
        cv2.putText(
            canvas,
            f"ICTC AI CAMERA [{self.camera_id}] - NO VIDEO SIGNAL",
            (210, 255),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.8,
            (56, 189, 248),
            2,
        )
        cv2.putText(
            canvas,
            f"Source: {self.cam_cfg.get('source')} | Auto-reconnecting...",
            (240, 295),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.58,
            (148, 163, 184),
            1,
        )
        return canvas

    def _handle_detections(self, rendered_hud: np.ndarray, detections: list[dict]):
        now = time.time()
        armed = _is_armed_now(self.cam_cfg.get("armed_schedule") or {})
        snoozed = self.is_snoozed()

        for det in detections:
            if not det.get("in_roi", True):
                continue

            tid = det["track_id"]
            ev_type = det.get("event_type", "stranger" if det["is_stranger"] else "known")

            if ev_type == "known":
                self.alert_streak[tid] = 0
                pname = det["name"]
                # Ghi nhat ky nguoi quen moi 120 giay de theo doi ra vao
                if now - self.last_known_log_by_name.get(pname, 0) >= 120:
                    self.last_known_log_by_name[pname] = now
                    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    snap_name = f"known_{stamp}_c{self.camera_id}_id{tid:02d}.jpg"
                    crop_name = f"face_{stamp}_c{self.camera_id}_id{tid:02d}.jpg"
                    cv2.imwrite(str(SNAPSHOTS_DIR / snap_name), rendered_hud)
                    crop_img = det["face_crop"] if det.get("face_crop") is not None and det["face_crop"].size > 0 else rendered_hud
                    cv2.imwrite(str(SNAPSHOTS_DIR / crop_name), crop_img)
                    event_id = log_security_event(
                        track_id=tid,
                        camera_name=self.name,
                        person_name=pname,
                        is_stranger=False,
                        similarity=det["similarity"],
                        snapshot_file=snap_name,
                        face_crop_file=crop_name,
                        notified_channels="Log",
                        camera_id=self.camera_id,
                        event_type="known",
                        liveness_score=det.get("liveness_score", 1.0),
                    )
                    if self.on_event:
                        self.on_event({
                            "event_id": event_id,
                            "camera_id": self.camera_id,
                            "camera_name": self.name,
                            "track_id": tid,
                            "person_name": pname,
                            "event_type": "known",
                            "is_stranger": False,
                            "similarity": round(det["similarity"] * 100, 1),
                            "liveness_score": round(det.get("liveness_score", 1.0) * 100, 1),
                            "snapshot_file": snap_name,
                            "face_crop_file": crop_name,
                            "notify": False,
                        })
                continue

            # Chong bao gia + Best-Shot Selection (luu khung hinh net nhat trong cua so xac nhan)
            q_score = float(det.get("quality_score", 50.0))
            crop_now = det["face_crop"] if det.get("face_crop") is not None and det["face_crop"].size > 0 else rendered_hud
            prev_best = self.best_shot_by_track.get(tid)
            if prev_best is None or q_score >= prev_best[0]:
                self.best_shot_by_track[tid] = (q_score, rendered_hud.copy(), crop_now.copy())

            req_frames = 1 if ev_type == "fire_smoke" else settings.stranger_confirm_frames
            self.alert_streak[tid] = self.alert_streak.get(tid, 0) + 1
            if self.alert_streak[tid] < req_frames:
                continue

            if snoozed and ev_type != "fire_smoke":
                continue

            # Dung khoa rieng cho loitering & fire_smoke de khong bi chan boi cooldown stranger truoc do
            cd_key = f"{tid}:{ev_type}"
            last_ts = self.last_alert_by_track.get(cd_key, 0)
            if now - last_ts < settings.alert_cooldown_seconds:
                continue

            self.last_alert_by_track[cd_key] = now
            best_q, best_hud, best_crop = self.best_shot_by_track.pop(tid, (q_score, rendered_hud, crop_now))

            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            snap_name = f"alert_{stamp}_c{self.camera_id}_id{tid:02d}.jpg"
            crop_name = f"face_{stamp}_c{self.camera_id}_id{tid:02d}.jpg"
            snap_path = SNAPSHOTS_DIR / snap_name
            crop_path = SNAPSHOTS_DIR / crop_name

            cv2.imwrite(str(snap_path), best_hud)
            cv2.imwrite(str(crop_path), best_crop)

            label_map = {
                "fire_smoke": "Cháy / Khói sớm (PCCC)",
                "loitering": f"Lảng vảng ({int(det.get('dwell_seconds', 0))}s)",
                "person_no_face": "Người chưa lộ mặt",
                "spoofing": "Giả mạo (Ảnh/Màn hình)",
                "blacklist": f"Blacklist: {det['name']}",
            }
            label_name = label_map.get(ev_type, "Người lạ")
            channels = "Zalo/Telegram/TTS" if (armed or ev_type == "fire_smoke") else "Log (Ngoài lịch trực)"
            event_id = log_security_event(
                track_id=tid,
                camera_name=self.name,
                person_name=label_name,
                is_stranger=True,
                similarity=det["similarity"],
                snapshot_file=snap_name,
                face_crop_file=crop_name,
                notified_channels=channels,
                camera_id=self.camera_id,
                event_type=ev_type,
                liveness_score=det.get("liveness_score", 1.0),
                dwell_seconds=det.get("dwell_seconds", 0.0),
                quality_score=best_q,
            )
            self._last_alert_ts = now
            if settings.clip_recording_enabled and self._ring_buffer:
                self._start_clip_export(event_id, list(self._ring_buffer), f"clip_{stamp}_c{self.camera_id}_ev{event_id}.mp4")
            if self.on_event:
                self.on_event({
                    "event_id": event_id,
                    "camera_id": self.camera_id,
                    "camera_name": self.name,
                    "track_id": tid,
                    "person_name": label_name,
                    "event_type": ev_type,
                    "is_stranger": True,
                    "similarity": round(det["similarity"] * 100, 1),
                    "liveness_score": round(det.get("liveness_score", 1.0) * 100, 1),
                    "dwell_seconds": det.get("dwell_seconds", 0.0),
                    "quality_score": best_q,
                    "snapshot_file": snap_name,
                    "face_crop_file": crop_name,
                    "snapshot_path": snap_path,
                    "face_crop_path": crop_path,
                    "notify": armed or ev_type == "fire_smoke",
                })

    def _start_clip_export(self, event_id: int, pre_frames: list[np.ndarray], clip_name: str):
        """Ghi clip su kien Pre-Roll (5s truoc) + Post-Roll (4s sau) thanh file .mp4."""
        def _rec():
            try:
                post_frames = []
                for _ in range(32):
                    if not self.running:
                        break
                    with self.lock:
                        f = self.hud_frame
                    if f is not None:
                        post_frames.append(cv2.resize(f, (640, 360)))
                    time.sleep(0.12)
                all_frames = pre_frames + post_frames
                if not all_frames:
                    return
                out_path = CLIPS_DIR / clip_name
                fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                writer = cv2.VideoWriter(str(out_path), fourcc, 8.0, (640, 360))
                for fr in all_frames:
                    writer.write(fr)
                writer.release()
                if out_path.exists() and out_path.stat().st_size > 1024:
                    update_event_clip(event_id, clip_name)
            except Exception:
                pass

        threading.Thread(target=_rec, daemon=True).start()

    def _emit_tamper_alert(self, reason: str, frame: np.ndarray):
        now = time.time()
        if not settings.tamper_alert_enabled or now - self._last_tamper_alert < 120:
            return
        self._last_tamper_alert = now
        self._last_alert_ts = now
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        snap_name = f"tamper_{stamp}_c{self.camera_id}.jpg"
        snap_path = SNAPSHOTS_DIR / snap_name
        cv2.imwrite(str(snap_path), frame)
        event_id = log_security_event(
            track_id=0,
            camera_name=self.name,
            person_name=reason,
            is_stranger=True,
            similarity=0.0,
            snapshot_file=snap_name,
            face_crop_file=snap_name,
            notified_channels="Zalo/Telegram/TTS",
            camera_id=self.camera_id,
            event_type="camera_tamper",
            liveness_score=1.0,
        )
        if self.on_event:
            self.on_event({
                "event_id": event_id,
                "camera_id": self.camera_id,
                "camera_name": self.name,
                "track_id": 0,
                "person_name": reason,
                "event_type": "camera_tamper",
                "is_stranger": True,
                "similarity": 0.0,
                "liveness_score": 100.0,
                "snapshot_file": snap_name,
                "face_crop_file": snap_name,
                "snapshot_path": snap_path,
                "face_crop_path": snap_path,
                "notify": True,
            })

    def _loop(self):
        self._open_camera()
        frame_idx = 0
        last_detections: list[dict] = []
        t_prev = time.time()

        while self.running:
            if not self.cam_cfg.get("enabled", True):
                time.sleep(0.5)
                continue

            ok, frame = (self.cap.read() if self.cap is not None else (False, None))
            if not ok or frame is None:
                self.connected = False
                placeholder = self._make_placeholder_frame()
                with self.lock:
                    self.raw_frame = placeholder
                    self.hud_frame = placeholder
                if self._ever_connected:
                    if self._disconnect_since == 0.0:
                        self._disconnect_since = time.time()
                    elif time.time() - self._disconnect_since >= 30.0:
                        self._emit_tamper_alert("Camera mất tín hiệu / Đứt kết nối", placeholder)
                time.sleep(2.0)
                if self.running:
                    self._open_camera()
                continue

            self.connected = True
            self._ever_connected = True
            self._disconnect_since = 0.0
            frame_idx += 1

            # Kiem tra che ong kinh / xit son (do bien thien pixel qua thap > 15s)
            if settings.tamper_alert_enabled and frame_idx % 10 == 0:
                small_g = cv2.cvtColor(cv2.resize(frame, (160, 90)), cv2.COLOR_BGR2GRAY)
                if float(np.std(small_g)) < 6.5:
                    if self._occluded_since == 0.0:
                        self._occluded_since = time.time()
                    elif time.time() - self._occluded_since >= 15.0:
                        self._emit_tamper_alert("Nghi bị che ống kính / Màn hình tối", frame)
                else:
                    self._occluded_since = 0.0

            if frame_idx % 2 == 0:
                last_detections = self.vision_engine.process_frame(
                    frame, camera_id=self.camera_id, roi_polygon=self.roi_polygon
                )

            rendered = (
                render_tactical_hud(frame, last_detections, self.name, self.roi_polygon, self.is_snoozed())
                if self.hud_enabled
                else frame.copy()
            )
            if frame_idx % 3 == 0:
                self._ring_buffer.append(cv2.resize(rendered, (640, 360)))
            self._handle_detections(rendered, last_detections)

            now = time.time()
            dt = max(0.001, now - t_prev)
            t_prev = now
            self.fps = round(0.85 * self.fps + 0.15 * (1.0 / dt), 1)

            with self.lock:
                self.raw_frame = frame.copy()
                self.hud_frame = rendered

            time.sleep(0.015)

    def get_jpeg_bytes(self) -> bytes:
        with self.lock:
            target = self.hud_frame if self.hud_frame is not None else self._make_placeholder_frame()
        ok, buf = cv2.imencode(".jpg", target, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
        return buf.tobytes() if ok else b""

    def get_raw_frame(self) -> np.ndarray | None:
        with self.lock:
            return self.raw_frame.copy() if self.raw_frame is not None else None

    def get_hud_frame(self) -> np.ndarray:
        with self.lock:
            return self.hud_frame.copy() if self.hud_frame is not None else self._make_placeholder_frame()


class CameraManager:
    def __init__(self, vision_engine: SecurityVisionEngine, on_event: Callable[[dict], None] | None = None):
        self.vision_engine = vision_engine
        self.on_event = on_event
        self.workers: dict[int, CameraWorker] = {}
        self.lock = threading.Lock()
        self.sync_from_db()

    def sync_from_db(self):
        cams = list_cameras()
        active_ids = {c["id"] for c in cams}
        with self.lock:
            # Stop removed cameras
            for cid in list(self.workers.keys()):
                if cid not in active_ids:
                    self.workers[cid].stop()
                    del self.workers[cid]
            # Add or update
            for c in cams:
                cid = c["id"]
                if cid in self.workers:
                    self.workers[cid].update_config(c)
                else:
                    self.workers[cid] = CameraWorker(c, self.vision_engine, on_event=self.on_event)

    def get_worker(self, camera_id: int | None = None) -> CameraWorker | None:
        with self.lock:
            if camera_id is not None and camera_id in self.workers:
                return self.workers[camera_id]
            return next(iter(self.workers.values()), None)

    def snooze_all(self, minutes: int = 15):
        with self.lock:
            for w in self.workers.values():
                w.snooze(minutes)

    def status_list(self) -> list[dict]:
        cams = list_cameras()
        out = []
        with self.lock:
            for c in cams:
                w = self.workers.get(c["id"])
                out.append({
                    **c,
                    "connected": w.connected if w else False,
                    "fps": w.fps if w else 0.0,
                    "snoozed": w.is_snoozed() if w else False,
                    "hud_enabled": w.hud_enabled if w else True,
                    "recent_alert": (time.time() - w._last_alert_ts < 30.0) if w else False,
                })
        return out
