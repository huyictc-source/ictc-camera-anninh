from collections import deque
import os
import sys
import threading
import time
from datetime import datetime
from typing import Callable

import cv2
import numpy as np

from app.config import CLIPS_DIR, SNAPSHOTS_DIR, settings
from app.database import list_cameras, log_security_event, record_attendance, update_event_clip
from app.detector import SecurityVisionEngine
from app.hud_renderer import render_tactical_hud

# Giam do tre RTSP xuong muc thap nhat (TCP khong vo hinh + nobuffer)
os.environ.setdefault(
    "OPENCV_FFMPEG_CAPTURE_OPTIONS",
    "rtsp_transport;tcp|fflags;nobuffer|flags;low_delay|max_delay;500000",
)

RESOLUTION_PRESETS = {
    "max_1080p": (1920, 1080),
    "720p": (1280, 720),
    "480p": (854, 480),
}


def _parse_source(raw: str):
    s = str(raw).strip()
    return int(s) if s.isdigit() else s


def _enhance_lowlight(frame: np.ndarray) -> np.ndarray:
    """Tang cuong chi tiet thieu sang (CLAHE tren kenh L) va lam net nhe."""
    lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
    l_enh = clahe.apply(l_ch)
    merged = cv2.merge((l_enh, a_ch, b_ch))
    return cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)


def _is_armed_now(schedule: dict) -> bool:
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
    return cur_hm >= start_str or cur_hm <= end_str


class CameraWorker:
    """
    Camera Worker hieu nang toi da (Dual-Thread Decoupled Architecture):
    - Luong 1 (Capture + HUD): doc khung hinh Full HD / 30-60 FPS (MJPG / RTSP low-latency) KHONG bi nghen boi AI.
    - Luong 2 (AI Inference): xu ly nhan dien khuon mat, Liveness, Loitering, Fire/Smoke bat dong bo tren khung hinh moi nhat.
    """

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
        self.resolution = "N/A"
        self.hud_enabled = True
        self.snooze_until = 0.0

        self.lock = threading.Lock()
        self._det_lock = threading.Lock()
        self._latest_detections: list[dict] = []
        self._ai_frame_seq = 0
        self._capture_seq = 0
        self._cached_jpeg_seq = -1
        self._cached_jpeg_bytes = b""

        self.last_alert_by_track: dict[str, float] = {}
        self.last_known_log_by_name: dict[str, float] = {}
        self.alert_streak: dict[int, int] = {}
        self.best_shot_by_track: dict[int, tuple[float, np.ndarray, np.ndarray]] = {}

        # Pre-roll ring buffer (960x540 HD ~ 5s) + Tamper detection
        self._ring_buffer: deque = deque(maxlen=50)
        self._ever_connected = False
        self._disconnect_since = 0.0
        self._occluded_since = 0.0
        self._last_tamper_alert = 0.0
        self._last_alert_ts = 0.0

        threading.Thread(target=self._loop, daemon=True).start()
        threading.Thread(target=self._ai_loop, daemon=True).start()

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

        src_raw = self.cam_cfg.get("source") or self.cam_cfg.get("sub_source")
        src = _parse_source(src_raw)
        try:
            if isinstance(src, int) and sys.platform == "win32":
                # DirectShow + MJPG mo khoa Full HD 1080p @ 30fps tren hau het Webcam Windows
                self.cap = cv2.VideoCapture(src, cv2.CAP_DSHOW)
                if self.cap and self.cap.isOpened():
                    self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
                    req_w, req_h = RESOLUTION_PRESETS.get(settings.camera_resolution, (1920, 1080))
                    self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, req_w)
                    self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, req_h)
                    self.cap.set(cv2.CAP_PROP_FPS, settings.camera_target_fps)
                    self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                    try:
                        self.cap.set(cv2.CAP_PROP_AUTOFOCUS, 1)
                    except Exception:
                        pass
            else:
                self.cap = cv2.VideoCapture(src, cv2.CAP_FFMPEG)
                if self.cap and self.cap.isOpened():
                    self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

            self.connected = bool(self.cap and self.cap.isOpened())
            if self.connected:
                aw = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
                ah = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
                if aw > 0 and ah > 0:
                    self.resolution = f"{aw}x{ah}"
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
        canvas = np.zeros((720, 1280, 3), dtype=np.uint8)
        canvas[:] = (15, 23, 42)
        cv2.rectangle(canvas, (24, 24), (1256, 696), (51, 65, 85), 1)
        cv2.putText(
            canvas,
            f"ICTC AI CAMERA [{self.camera_id}] - NO VIDEO SIGNAL",
            (310, 340),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.95,
            (56, 189, 248),
            2,
        )
        cv2.putText(
            canvas,
            f"Source: {self.cam_cfg.get('source')} | Auto-reconnecting...",
            (360, 390),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            (148, 163, 184),
            1,
        )
        return canvas

    def _start_clip_export(self, event_id: int, pre_frames: list[np.ndarray], clip_name: str):
        def _rec():
            try:
                post_frames = []
                for _ in range(42):
                    if not self.running:
                        break
                    with self.lock:
                        f = self.hud_frame
                    if f is not None:
                        post_frames.append(cv2.resize(f, (960, 540)))
                    time.sleep(0.09)
                all_frames = pre_frames + post_frames
                if not all_frames:
                    return
                out_path = CLIPS_DIR / clip_name
                fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                writer = cv2.VideoWriter(str(out_path), fourcc, 12.0, (960, 540))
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
        cv2.imwrite(str(snap_path), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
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
                if settings.attendance_enabled and det.get("person_id", 0) > 0:
                    try:
                        record_attendance(
                            person_id=det["person_id"],
                            person_name=pname,
                            role=det.get("role", "Nhân sự"),
                            camera_name=self.name,
                            work_start_time=settings.work_start_time,
                        )
                    except Exception:
                        pass
                if now - self.last_known_log_by_name.get(pname, 0) >= 120:
                    self.last_known_log_by_name[pname] = now
                    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    snap_name = f"known_{stamp}_c{self.camera_id}_id{tid:02d}.jpg"
                    crop_name = f"face_{stamp}_c{self.camera_id}_id{tid:02d}.jpg"
                    cv2.imwrite(str(SNAPSHOTS_DIR / snap_name), rendered_hud, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
                    crop_img = det["face_crop"] if det.get("face_crop") is not None and det["face_crop"].size > 0 else rendered_hud
                    cv2.imwrite(str(SNAPSHOTS_DIR / crop_name), crop_img, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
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

            q_score = float(det.get("quality_score", 50.0))
            crop_now = det["face_crop"] if det.get("face_crop") is not None and det["face_crop"].size > 0 else rendered_hud
            prev_best = self.best_shot_by_track.get(tid)
            if prev_best is None or q_score >= prev_best[0]:
                self.best_shot_by_track[tid] = (q_score, rendered_hud.copy(), crop_now.copy())

            instant_types = ("fire_smoke", "fall_detected", "pet_detected", "phone_usage", "sleeping_desk", "desk_absence")
            req_frames = 1 if ev_type in instant_types else settings.stranger_confirm_frames
            self.alert_streak[tid] = self.alert_streak.get(tid, 0) + 1
            if self.alert_streak[tid] < req_frames:
                continue

            if snoozed and ev_type not in ("fire_smoke", "fall_detected"):
                continue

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

            cv2.imwrite(str(snap_path), best_hud, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
            cv2.imwrite(str(crop_path), best_crop, [int(cv2.IMWRITE_JPEG_QUALITY), 95])

            label_map = {
                "fall_detected": det.get("name", "Ngất xỉu / Té ngã đột ngột"),
                "pet_detected": det.get("name", "Thú nuôi xâm nhập"),
                "phone_usage": det.get("name", "Cán bộ dùng điện thoại trong giờ làm"),
                "sleeping_desk": det.get("name", "Cán bộ nghi ngủ gục / bất động"),
                "desk_absence": det.get("name", "Rời vị trí trực quá thời gian"),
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

    def _ai_loop(self):
        """Luong AI doc lap: xu ly khung hinh moi nhat ma khong bao gio chan toc do FPS cua camera."""
        while self.running:
            if not self.connected or not self.cam_cfg.get("enabled", True):
                time.sleep(0.2)
                continue
            with self.lock:
                seq = self._capture_seq
                frame = self.raw_frame.copy() if (self.raw_frame is not None and seq != self._ai_frame_seq) else None
            if frame is None:
                time.sleep(0.02)
                continue
            self._ai_frame_seq = seq
            try:
                dets = self.vision_engine.process_frame(
                    frame, camera_id=self.camera_id, roi_polygon=self.roi_polygon
                )
                with self._det_lock:
                    self._latest_detections = dets
                if dets:
                    rendered = render_tactical_hud(frame, dets, self.name, self.roi_polygon, self.is_snoozed())
                    self._handle_detections(rendered, dets)
            except Exception:
                time.sleep(0.1)

    def _loop(self):
        self._open_camera()
        frame_idx = 0
        t_prev = time.time()

        while self.running:
            if not self.cam_cfg.get("enabled", True):
                time.sleep(0.4)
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
                time.sleep(1.5)
                if self.running:
                    self._open_camera()
                continue

            self.connected = True
            self._ever_connected = True
            self._disconnect_since = 0.0
            frame_idx += 1

            h, w = frame.shape[:2]
            self.resolution = f"{w}x{h}"

            if settings.camera_enhance_lowlight:
                frame = _enhance_lowlight(frame)

            if settings.tamper_alert_enabled and frame_idx % 15 == 0:
                small_g = cv2.cvtColor(cv2.resize(frame, (160, 90)), cv2.COLOR_BGR2GRAY)
                if float(np.std(small_g)) < 6.5:
                    if self._occluded_since == 0.0:
                        self._occluded_since = time.time()
                    elif time.time() - self._occluded_since >= 15.0:
                        self._emit_tamper_alert("Nghi bị che ống kính / Màn hình tối", frame)
                else:
                    self._occluded_since = 0.0

            with self._det_lock:
                cur_dets = list(self._latest_detections)

            rendered = (
                render_tactical_hud(frame, cur_dets, self.name, self.roi_polygon, self.is_snoozed())
                if self.hud_enabled
                else frame
            )
            if frame_idx % 2 == 0:
                self._ring_buffer.append(cv2.resize(rendered, (960, 540)))

            now = time.time()
            dt = max(0.001, now - t_prev)
            t_prev = now
            self.fps = round(0.85 * self.fps + 0.15 * (1.0 / dt), 1)

            with self.lock:
                self.raw_frame = frame
                self.hud_frame = rendered
                self._capture_seq += 1

    def get_jpeg_bytes(self) -> bytes:
        with self.lock:
            if self._capture_seq > 0 and self._capture_seq == self._cached_jpeg_seq and self._cached_jpeg_bytes:
                return self._cached_jpeg_bytes
            target = self.hud_frame if self.hud_frame is not None else self._make_placeholder_frame()
            seq = self._capture_seq
        q = max(60, min(98, settings.stream_jpeg_quality))
        ok, buf = cv2.imencode(".jpg", target, [int(cv2.IMWRITE_JPEG_QUALITY), q])
        jpg = buf.tobytes() if ok else b""
        if jpg:
            with self.lock:
                self._cached_jpeg_seq = seq
                self._cached_jpeg_bytes = jpg
        return jpg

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
            for cid in list(self.workers.keys()):
                if cid not in active_ids:
                    self.workers[cid].stop()
                    del self.workers[cid]
            for c in cams:
                cid = c["id"]
                if cid in self.workers:
                    self.workers[cid].update_config(c)
                else:
                    self.workers[cid] = CameraWorker(c, self.vision_engine, on_event=self.on_event)

    def restart_all(self):
        with self.lock:
            for w in self.workers.values():
                w.restart()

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
                    "resolution": w.resolution if w else "N/A",
                    "snoozed": w.is_snoozed() if w else False,
                    "hud_enabled": w.hud_enabled if w else True,
                    "recent_alert": (time.time() - w._last_alert_ts < 30.0) if w else False,
                })
        return out
