import asyncio
import csv
import ctypes
import io
import json
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

import cv2
import numpy as np
import uvicorn
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.ai_pack import download_ai_pack_async, get_ai_pack_status
from app.auth import get_session_role, hash_pin, is_pin_lock_enabled, require_admin, verify_and_login
from app.camera_manager import CameraManager
from app.config import BASE_DIR, CLIPS_DIR, EMAP_DIR, KNOWN_FACES_DIR, SNAPSHOTS_DIR, WEB_DIR, settings
from app.go2rtc_bridge import download_go2rtc_async, get_go2rtc_status, sync_and_start_go2rtc
from app.licensing import activate_license_key, get_license_status
from app.onvif_discovery import discover_lan_cameras
from app.system_tools import (
    create_backup_bytes,
    get_autostart_enabled,
    get_storage_stats,
    open_data_folder_in_explorer,
    restore_backup_bytes,
    set_autostart_enabled,
)
from app.tts_engine import speak_vietnamese_async
from app.updater import check_github_update, get_update_progress, start_download_and_install_async
from app.version import APP_VERSION
from app.wifi_csi import WiFiCSIEngine, list_serial_ports
from app.database import (
    add_camera,
    add_known_person,
    add_person_sample,
    cleanup_old_events,
    delete_camera,
    delete_known_person,
    get_analytics_summary,
    get_camera,
    get_event,
    init_db,
    list_attendance,
    list_attendance_month,
    list_audit_logs,
    list_cameras,
    list_emap_pins,
    list_known_persons,
    list_recent_events,
    log_audit,
    log_security_event,
    save_emap_pin,
    update_camera,
    update_event_ai_summary,
    update_event_status,
    update_known_person,
)
from app.detector import SecurityVisionEngine
from app.vlm_analyzer import analyze_event_image
from app.notifier import (
    TelegramTwoWayWorker,
    build_alert_caption,
    dispatch_alert_async,
    play_windows_alert_sound,
    send_telegram_alert,
    send_zalo_bot_alert,
)

# Dinh danh AppUserModelID rieng tren Windows Taskbar
if sys.platform == "win32":
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ICTC.CameraAnNinh.AIGuard.2.0")
    except Exception:
        pass

init_db()

# Tu dong don dep snapshot cu theo Retention Policy khi khoi dong
for old_file in cleanup_old_events(settings.retention_days):
    try:
        p = SNAPSHOTS_DIR / old_file
        if p.exists():
            p.unlink()
    except Exception:
        pass

app = FastAPI(title="ICTC Camera An Ninh AI", version=APP_VERSION)
vision_engine = SecurityVisionEngine()


class WebSocketHub:
    def __init__(self):
        self.clients: set[WebSocket] = set()
        self.loop: asyncio.AbstractEventLoop | None = None

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.loop = asyncio.get_running_loop()
        self.clients.add(ws)

    def disconnect(self, ws: WebSocket):
        self.clients.discard(ws)

    def broadcast_threadsafe(self, payload: dict):
        if not self.clients or self.loop is None:
            return
        msg = json.dumps(payload, ensure_ascii=False)

        async def _send_all():
            dead = []
            for ws in list(self.clients):
                try:
                    await ws.send_text(msg)
                except Exception:
                    dead.append(ws)
            for ws in dead:
                self.clients.discard(ws)

        try:
            asyncio.run_coroutine_threadsafe(_send_all(), self.loop)
        except Exception:
            pass


ws_hub = WebSocketHub()
_desktop_listeners: list[Callable[[dict], None]] = []


def register_desktop_alert_listener(cb: Callable[[dict], None]):
    _desktop_listeners.append(cb)


def _on_vlm_summary_ready(event_id: int, summary: str):
    update_event_ai_summary(event_id, summary)
    ws_hub.broadcast_threadsafe({
        "type": "event_updated",
        "data": {"id": event_id, "ai_summary": summary},
    })


def _on_camera_event(ev: dict):
    # Sensor Fusion: Camera bi che ong kinh / mat tin hieu + Song Wi-Fi CSI dang co nguoi di chuyen -> Bao dong do!
    if ev.get("event_type") == "camera_tamper" and wifi_csi.is_active_motion():
        ev["event_type"] = "tamper_fusion"
        ev["person_name"] = f"{ev['person_name']} + Sóng Wi-Fi có người ({wifi_csi.occupancy_estimate})"

    # 1. Dispatch external alerts (Zalo, Telegram, TTS, VLM, ICTC Webhook)
    if ev.get("is_stranger") and ev.get("notify"):
        dispatch_alert_async(
            event_id=ev["event_id"],
            track_id=ev["track_id"],
            camera_name=ev["camera_name"],
            similarity_pct=ev["similarity"],
            snapshot_path=ev["snapshot_path"],
            camera_id=ev["camera_id"],
            event_type=ev["event_type"],
            person_name=ev["person_name"],
            liveness_pct=ev.get("liveness_score", 100.0),
            on_vlm_summary=_on_vlm_summary_ready,
        )

    # 2. Push real-time event to Web UI via WebSocket
    ws_payload = {
        "type": "security_event",
        "data": {
            "id": ev["event_id"],
            "camera_id": ev["camera_id"],
            "camera_name": ev["camera_name"],
            "track_id": ev["track_id"],
            "person_name": ev["person_name"],
            "event_type": ev["event_type"],
            "is_stranger": ev["is_stranger"],
            "similarity": ev["similarity"],
            "liveness_score": ev.get("liveness_score", 100.0),
            "snapshot_file": ev["snapshot_file"],
            "face_crop_file": ev["face_crop_file"],
            "created_at": datetime.now().strftime("%H:%M:%S %d/%m/%Y"),
            "status": "new",
        },
    }
    ws_hub.broadcast_threadsafe(ws_payload)

    # 3. Notify Desktop Popup listener if stranger/spoof/blacklist
    if ev.get("is_stranger") and ev.get("notify") and settings.desktop_popup_enabled:
        for cb in _desktop_listeners:
            try:
                cb(ev)
            except Exception:
                pass


def _on_wifi_csi_alert(payload: dict):
    worker = camera_manager.get_worker(None)
    cam_name = worker.name if worker else settings.camera_name
    cid = worker.camera_id if worker else 1
    snap = worker.get_hud_frame() if worker else np.zeros((360, 640, 3), dtype=np.uint8)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    snap_name = f"wificsi_{stamp}.jpg"
    snap_path = SNAPSHOTS_DIR / snap_name
    cv2.imwrite(str(snap_path), snap, [int(cv2.IMWRITE_JPEG_QUALITY), 90])

    label = f"Sóng Wi-Fi CSI (Index {payload['motion_index']} · {payload['occupancy_estimate']})"
    event_id = log_security_event(
        track_id=88,
        camera_name=cam_name,
        person_name=label,
        is_stranger=True,
        similarity=min(0.99, payload["motion_index"] / 10.0),
        snapshot_file=snap_name,
        face_crop_file=snap_name,
        notified_channels="Zalo/Telegram/TTS",
        camera_id=cid,
        event_type="wifi_csi_motion",
        liveness_score=1.0,
    )
    _on_camera_event({
        "event_id": event_id,
        "camera_id": cid,
        "camera_name": cam_name,
        "track_id": 88,
        "person_name": label,
        "event_type": "wifi_csi_motion",
        "is_stranger": True,
        "similarity": round(min(99.0, payload["motion_index"] * 10.0), 1),
        "liveness_score": 100.0,
        "snapshot_file": snap_name,
        "face_crop_file": snap_name,
        "snapshot_path": snap_path,
        "face_crop_path": snap_path,
        "notify": True,
    })


wifi_csi = WiFiCSIEngine(on_motion_alert=_on_wifi_csi_alert)
camera_manager = CameraManager(vision_engine, on_event=_on_camera_event)

# Lang nghe phan hoi 2 chieu Telegram neu bat
telegram_two_way = TelegramTwoWayWorker(
    on_ack=lambda eid: update_event_status(eid, "acknowledged"),
    on_snooze=lambda cid, mins: (camera_manager.get_worker(cid).snooze(mins) if camera_manager.get_worker(cid) else None),
    on_siren=lambda cid: threading.Thread(target=play_windows_alert_sound, kwargs={"siren": True}, daemon=True).start(),
)

app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")
app.mount("/snapshots", StaticFiles(directory=str(SNAPSHOTS_DIR)), name="snapshots")
app.mount("/known_faces", StaticFiles(directory=str(KNOWN_FACES_DIR)), name="known_faces")
app.mount("/clips", StaticFiles(directory=str(CLIPS_DIR)), name="clips")
app.mount("/emap_files", StaticFiles(directory=str(EMAP_DIR)), name="emap_files")


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html")


@app.websocket("/ws/events")
async def ws_events(ws: WebSocket):
    await ws_hub.connect(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        ws_hub.disconnect(ws)
    except Exception:
        ws_hub.disconnect(ws)


# ================= STREAMING & CAMERAS =================

def _mjpeg_generator(camera_id: int | None):
    while True:
        worker = camera_manager.get_worker(camera_id)
        if worker is not None:
            jpg = worker.get_jpeg_bytes()
            if jpg:
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n"
        time.sleep(0.028)


@app.get("/api/stream")
def video_stream_primary():
    return StreamingResponse(_mjpeg_generator(None), media_type="multipart/x-mixed-replace; boundary=frame")


@app.get("/api/cameras/{camera_id}/stream")
def video_stream_by_camera(camera_id: int):
    return StreamingResponse(_mjpeg_generator(camera_id), media_type="multipart/x-mixed-replace; boundary=frame")


@app.get("/api/cameras")
def api_list_cameras():
    return camera_manager.status_list()


@app.post("/api/cameras", dependencies=[Depends(require_admin)])
def api_add_camera(payload: dict):
    lic = get_license_status()
    current_cams = list_cameras()
    if len(current_cams) >= lic["max_cameras"]:
        raise HTTPException(
            status_code=403,
            detail=f"Gói bản quyền hiện tại ({lic['tier_label']}) chỉ hỗ trợ tối đa {lic['max_cameras']} camera. Vui lòng nâng cấp License Key!",
        )
    name = (payload.get("name") or "").strip()
    source = str(payload.get("source") or "").strip()
    sub_source = str(payload.get("sub_source") or "").strip()
    if not name or not source:
        raise HTTPException(status_code=400, detail="Vui lòng nhập tên camera và nguồn video (0 hoặc rtsp://...).")
    cam_id = add_camera(name=name, source=source, sub_source=sub_source, enabled=bool(payload.get("enabled", True)))
    camera_manager.sync_from_db()
    log_audit("ADD_CAMERA", f"Thêm camera #{cam_id}: {name} ({source})")
    return {"ok": True, "id": cam_id}


@app.put("/api/cameras/{camera_id}")
def api_update_camera(camera_id: int, payload: dict):
    if not get_camera(camera_id):
        raise HTTPException(status_code=404, detail="Không tìm thấy camera.")
    update_camera(camera_id, payload)
    camera_manager.sync_from_db()
    return {"ok": True}


@app.delete("/api/cameras/{camera_id}", dependencies=[Depends(require_admin)])
def api_delete_camera(camera_id: int):
    cams = list_cameras()
    if len(cams) <= 1:
        raise HTTPException(status_code=400, detail="Hệ thống cần giữ lại ít nhất 1 camera.")
    delete_camera(camera_id)
    camera_manager.sync_from_db()
    log_audit("DELETE_CAMERA", f"Xóa camera #{camera_id}")
    return {"ok": True}


@app.post("/api/cameras/{camera_id}/roi", dependencies=[Depends(require_admin)])
def api_save_camera_roi(camera_id: int, payload: dict):
    pts = payload.get("roi_polygon", [])
    if not isinstance(pts, list):
        raise HTTPException(status_code=400, detail="Dữ liệu đa giác ROI không hợp lệ.")
    update_camera(camera_id, {"roi_polygon": pts})
    camera_manager.sync_from_db()
    log_audit("UPDATE_ROI", f"Cập nhật Vùng Cấm ROI camera #{camera_id} ({len(pts)} đỉnh)")
    return {"ok": True, "points": len(pts)}


@app.post("/api/cameras/{camera_id}/snooze")
def api_snooze_camera(camera_id: int, payload: dict | None = None):
    minutes = int((payload or {}).get("minutes", 15))
    worker = camera_manager.get_worker(camera_id)
    if not worker:
        raise HTTPException(status_code=404, detail="Không tìm thấy camera.")
    if minutes <= 0:
        worker.clear_snooze()
    else:
        worker.snooze(minutes)
    return {"ok": True, "snoozed": worker.is_snoozed()}


@app.post("/api/cameras/{camera_id}/hud")
def api_toggle_hud(camera_id: int, payload: dict):
    worker = camera_manager.get_worker(camera_id)
    if not worker:
        raise HTTPException(status_code=404, detail="Không tìm thấy camera.")
    worker.hud_enabled = bool(payload.get("enabled", True))
    return {"ok": True, "hud_enabled": worker.hud_enabled}


@app.post("/api/snooze-all")
def api_snooze_all(payload: dict | None = None):
    minutes = int((payload or {}).get("minutes", 15))
    camera_manager.snooze_all(minutes)
    return {"ok": True, "minutes": minutes}


@app.post("/api/siren")
def api_trigger_siren():
    threading.Thread(target=play_windows_alert_sound, kwargs={"siren": True}, daemon=True).start()
    return {"ok": True}


# ================= STATUS & ANALYTICS =================

@app.get("/api/status")
def api_status():
    cams = camera_manager.status_list()
    primary = cams[0] if cams else {"name": settings.camera_name, "fps": 0.0, "connected": False}
    summary = get_analytics_summary(days=7)
    return {
        "version": APP_VERSION,
        "license": get_license_status(),
        "autostart": get_autostart_enabled(),
        "engine_mode": vision_engine.mode,
        "execution_provider": vision_engine.execution_provider,
        "liveness_engine": vision_engine.liveness.engine,
        "liveness_enabled": settings.liveness_enabled,
        "fire_smoke_enabled": settings.fire_smoke_enabled,
        "fire_smoke_engine": vision_engine.fire_smoke.engine,
        "loitering_enabled": settings.loitering_enabled,
        "loitering_seconds": settings.loitering_seconds,
        "vlm_enabled": settings.vlm_enabled,
        "camera_name": primary["name"],
        "fps": primary["fps"],
        "cameras_total": len(cams),
        "cameras_online": sum(1 for c in cams if c["connected"]),
        "unread_alerts": summary["unread_alerts"],
        "today_strangers": summary["today_strangers"],
        "today_known": summary["today_known"],
        "known_total": summary["known_total"],
        "wifi_csi_state": wifi_csi.get_status()["presence_state"],
    }


@app.get("/api/analytics/summary")
def api_analytics_summary(days: int = Query(7, ge=1, le=90)):
    return get_analytics_summary(days=days)


@app.get("/api/analytics/export")
def api_export_csv():
    events = list_recent_events(limit=500)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "Thời gian", "Camera", "Loại sự kiện", "Đối tượng", "Độ tương đồng (%)", "Liveness (%)", "Dừng (s)", "Mô tả AI (VLM)", "Trạng thái", "Kênh cảnh báo"])
    for ev in events:
        writer.writerow([
            ev["id"],
            ev["created_at"],
            ev["camera_name"],
            ev["event_type"],
            ev["person_name"],
            ev["similarity"],
            ev["liveness_score"],
            ev.get("dwell_seconds", 0),
            ev.get("ai_summary", ""),
            ev["status"],
            ev["notified_channels"],
        ])
    # UTF-8 BOM de Excel mo tieng Viet khong bi loi font
    content = ("\ufeff" + buf.getvalue()).encode("utf-8")
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="ictc_security_report_{stamp}.csv"'},
    )


# ================= KNOWN PERSONS (MULTI-EMBEDDING & CATEGORIES) =================

@app.get("/api/known")
def api_list_known():
    return list_known_persons(include_embeddings=False)


@app.patch("/api/known/{person_id}")
def api_update_known(person_id: int, payload: dict):
    update_known_person(
        person_id,
        name=payload.get("name"),
        role=payload.get("role"),
        category=payload.get("category"),
    )
    vision_engine.reload_known_faces()
    return {"ok": True}


@app.delete("/api/known/{person_id}", dependencies=[Depends(require_admin)])
def api_delete_known(person_id: int):
    delete_known_person(person_id)
    vision_engine.reload_known_faces()
    log_audit("DELETE_PERSON", f"Xóa hồ sơ nhân sự #{person_id}")
    return {"ok": True}


@app.post("/api/enroll", dependencies=[Depends(require_admin)])
async def api_enroll(
    name: str = Form(...),
    role: str = Form("Nhân sự"),
    category: str = Form("staff"),
    camera_id: int | None = Form(None),
    photo: UploadFile | None = File(None),
):
    if photo is not None and photo.filename:
        raw = await photo.read()
        arr = np.frombuffer(raw, np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    else:
        worker = camera_manager.get_worker(camera_id)
        img = worker.get_raw_frame() if worker else None

    if img is None:
        raise HTTPException(status_code=400, detail="Không đọc được hình ảnh từ Camera hoặc file tải lên.")

    emb, crop = vision_engine.extract_single_embedding(img)
    if emb is None or crop is None:
        raise HTTPException(status_code=400, detail="Không phát hiện thấy khuôn mặt rõ nét trong khung hình!")

    filename = f"known_{int(time.time() * 1000)}.jpg"
    cv2.imwrite(str(KNOWN_FACES_DIR / filename), crop)

    person_id = add_known_person(name=name, role=role, image_path=filename, embedding=emb, category=category)
    vision_engine.reload_known_faces()
    return {"ok": True, "id": person_id, "name": name, "category": category}


@app.post("/api/known/{person_id}/samples")
async def api_add_person_sample(
    person_id: int,
    camera_id: int | None = Form(None),
    photo: UploadFile | None = File(None),
):
    if photo is not None and photo.filename:
        raw = await photo.read()
        arr = np.frombuffer(raw, np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    else:
        worker = camera_manager.get_worker(camera_id)
        img = worker.get_raw_frame() if worker else None

    if img is None:
        raise HTTPException(status_code=400, detail="Không đọc được hình ảnh.")

    emb, crop = vision_engine.extract_single_embedding(img)
    if emb is None or crop is None:
        raise HTTPException(status_code=400, detail="Không tìm thấy khuôn mặt rõ nét để thêm mẫu!")

    filename = f"sample_{person_id}_{int(time.time() * 1000)}.jpg"
    cv2.imwrite(str(KNOWN_FACES_DIR / filename), crop)
    add_person_sample(person_id, filename, emb)
    vision_engine.reload_known_faces()
    return {"ok": True}


# ================= EVENTS & 1-CLICK ENROLL =================

@app.get("/api/events")
def api_events(
    limit: int = Query(50, ge=1, le=200),
    event_type: str = Query("all"),
    camera_id: int | None = Query(None),
    status: str = Query("all"),
    q: str | None = Query(None),
):
    return list_recent_events(limit=limit, event_type=event_type, camera_id=camera_id, status=status, query=q)


@app.patch("/api/events/{event_id}/status")
def api_update_event_status(event_id: int, payload: dict):
    st = payload.get("status", "acknowledged")
    update_event_status(event_id, st)
    return {"ok": True, "status": st}


@app.post("/api/events/{event_id}/analyze")
def api_analyze_event_vlm(event_id: int):
    """Phan tich thu cong anh bang chung bang AI Vision (VLM) theo yeu cau."""
    ev = get_event(event_id)
    if not ev:
        raise HTTPException(status_code=404, detail="Không tìm thấy sự kiện.")
    snap_file = ev.get("snapshot_file") or ev.get("face_crop_file")
    if not snap_file:
        raise HTTPException(status_code=400, detail="Sự kiện không có ảnh bằng chứng.")
    ok, result = analyze_event_image(
        SNAPSHOTS_DIR / snap_file,
        event_type=ev.get("event_type", "stranger"),
        camera_name=ev.get("camera_name", ""),
    )
    if not ok:
        raise HTTPException(status_code=400, detail=result)
    _on_vlm_summary_ready(event_id, result)
    return {"ok": True, "ai_summary": result}


@app.post("/api/events/{event_id}/enroll", dependencies=[Depends(require_admin)])
def api_enroll_from_event(event_id: int, payload: dict):
    """1-Click dinh danh nguoi la tu anh bang chung thanh Nhan su / VIP / Blacklist."""
    ev = get_event(event_id)
    if not ev:
        raise HTTPException(status_code=404, detail="Không tìm thấy sự kiện.")
    name = (payload.get("name") or "").strip()
    role = (payload.get("role") or "Nhân sự").strip()
    category = payload.get("category", "staff")
    if not name:
        raise HTTPException(status_code=400, detail="Vui lòng nhập họ tên đối tượng.")

    # Thu doc anh crop truoc, fallback sang snapshot toan canh
    img = None
    for fname in (ev.get("face_crop_file"), ev.get("snapshot_file")):
        if fname:
            p = SNAPSHOTS_DIR / fname
            if p.exists():
                candidate = cv2.imread(str(p))
                if candidate is not None:
                    emb, crop = vision_engine.extract_single_embedding(candidate)
                    if emb is not None and crop is not None:
                        img = (emb, crop)
                        break

    if img is None:
        raise HTTPException(status_code=400, detail="Không trích xuất được khuôn mặt từ ảnh sự kiện này.")

    emb, crop = img
    filename = f"known_ev{event_id}_{int(time.time())}.jpg"
    cv2.imwrite(str(KNOWN_FACES_DIR / filename), crop)
    person_id = add_known_person(name=name, role=role, image_path=filename, embedding=emb, category=category)
    update_event_status(event_id, "enrolled", person_name=name)
    vision_engine.reload_known_faces()
    return {"ok": True, "person_id": person_id, "name": name}


@app.post("/api/test-alert")
def api_test_alert(camera_id: int | None = None):
    worker = camera_manager.get_worker(camera_id)
    cam_name = worker.name if worker else settings.camera_name
    cid = worker.camera_id if worker else 1
    snap = worker.get_hud_frame() if worker else np.zeros((360, 640, 3), dtype=np.uint8)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    snap_name = f"test_{stamp}.jpg"
    snap_path = SNAPSHOTS_DIR / snap_name
    cv2.imwrite(str(snap_path), snap)

    event_id = log_security_event(
        track_id=1,
        camera_name=cam_name,
        person_name="Người lạ (Test)",
        is_stranger=True,
        similarity=0.0,
        snapshot_file=snap_name,
        face_crop_file=snap_name,
        notified_channels="Test Manual",
        camera_id=cid,
        event_type="stranger",
        liveness_score=0.98,
    )
    caption = build_alert_caption(event_id, 1, cam_name, 0.0)
    z_ok, z_msg = send_zalo_bot_alert(caption, snap_path, event_id=event_id, camera_id=cid)
    t_ok, t_msg = send_telegram_alert(caption, snap_path, event_id=event_id, camera_id=cid)

    ws_hub.broadcast_threadsafe({
        "type": "security_event",
        "data": {
            "id": event_id,
            "camera_id": cid,
            "camera_name": cam_name,
            "track_id": 1,
            "person_name": "Người lạ (Test)",
            "event_type": "stranger",
            "is_stranger": True,
            "similarity": 0.0,
            "liveness_score": 98.0,
            "snapshot_file": snap_name,
            "face_crop_file": snap_name,
            "created_at": datetime.now().strftime("%H:%M:%S %d/%m/%Y"),
            "status": "new",
        },
    })
    return {"ok": True, "event_id": event_id, "message": f"Đã ghi sự kiện #{event_id} | {z_msg} | {t_msg}"}


# ================= SETTINGS =================

@app.get("/api/update/check")
def api_check_update():
    return check_github_update()


@app.post("/api/update/download", dependencies=[Depends(require_admin)])
def api_start_update_download(payload: dict):
    dl_url = (payload.get("download_url") or "").strip()
    if not dl_url:
        raise HTTPException(status_code=400, detail="Thiếu đường dẫn tải bản cập nhật.")
    try:
        start_download_and_install_async(
            download_url=dl_url,
            asset_name=payload.get("asset_name", ""),
            checksum_url=payload.get("checksum_url", ""),
            launch_installer=bool(payload.get("launch_installer", True)),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    log_audit("AUTO_UPDATE", f"Bắt đầu tải bản cập nhật: {payload.get('asset_name', dl_url)}")
    return {"ok": True}


@app.get("/api/update/progress")
def api_update_progress():
    return get_update_progress()


# ================= LICENSE, AUDIT, BACKUP & E-MAP =================

@app.get("/api/license")
def api_get_license():
    return get_license_status()


@app.post("/api/license/activate", dependencies=[Depends(require_admin)])
def api_activate_license(payload: dict):
    key = (payload.get("license_key") or "").strip()
    ok, res = activate_license_key(key)
    if not ok:
        raise HTTPException(status_code=400, detail=res.get("error", "Key bản quyền không hợp lệ."))
    log_audit("ACTIVATE_LICENSE", f"Kích hoạt gói {res.get('tier_label')} (Hết hạn: {res.get('expires_at')})")
    return {"ok": True, "license": res}


@app.get("/api/system/autostart")
def api_get_autostart():
    return {"enabled": get_autostart_enabled()}


@app.post("/api/system/autostart")
def api_set_autostart(payload: dict):
    enabled = bool(payload.get("enabled", False))
    ok, msg = set_autostart_enabled(enabled)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    log_audit("AUTOSTART", msg)
    return {"ok": True, "enabled": enabled, "message": msg}


@app.get("/api/system/backup", dependencies=[Depends(require_admin)])
def api_download_backup():
    raw = create_backup_bytes()
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    log_audit("BACKUP", f"Xuất file sao lưu ictc_backup_{stamp}.ictcbackup")
    return Response(
        content=raw,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="ictc_backup_{stamp}.ictcbackup"'},
    )


@app.post("/api/system/restore", dependencies=[Depends(require_admin)])
async def api_restore_backup(file: UploadFile = File(...)):
    raw = await file.read()
    ok, msg = restore_backup_bytes(raw)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    settings.reload()
    init_db()
    vision_engine.reload_known_faces()
    camera_manager.sync_from_db()
    log_audit("RESTORE", f"Khôi phục dữ liệu từ {file.filename}")
    return {"ok": True, "message": msg}


@app.get("/api/system/storage")
def api_get_storage():
    return get_storage_stats()


@app.post("/api/system/open-data-dir")
def api_open_data_dir():
    ok, msg = open_data_folder_in_explorer()
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg}


@app.get("/api/audit")
def api_list_audit():
    return list_audit_logs(80)


@app.get("/api/emap")
def api_get_emap():
    floor_img = ""
    for f in sorted(EMAP_DIR.glob("floorplan.*")):
        floor_img = f"/emap_files/{f.name}?t={int(f.stat().st_mtime)}"
        break
    return {
        "image_url": floor_img,
        "pins": list_emap_pins(),
        "cameras": camera_manager.status_list(),
    }


@app.post("/api/emap/upload")
async def api_upload_emap(file: UploadFile = File(...)):
    ext = Path(file.filename or "map.png").suffix.lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp"):
        raise HTTPException(status_code=400, detail="Chỉ hỗ trợ ảnh PNG/JPG/WEBP cho sơ đồ mặt bằng.")
    for old in EMAP_DIR.glob("floorplan.*"):
        old.unlink(missing_ok=True)
    target = EMAP_DIR / f"floorplan{ext}"
    target.write_bytes(await file.read())
    log_audit("UPLOAD_EMAP", f"Tải lên sơ đồ mặt bằng ({file.filename})")
    return {"ok": True, "image_url": f"/emap_files/{target.name}?t={int(time.time())}"}


@app.post("/api/emap/pin")
def api_save_emap_pin(payload: dict):
    cid = int(payload.get("camera_id", 0))
    x = float(payload.get("x_norm", 0.5))
    y = float(payload.get("y_norm", 0.5))
    if cid <= 0:
        raise HTTPException(status_code=400, detail="Thiếu camera_id.")
    save_emap_pin(cid, max(0.02, min(0.98, x)), max(0.02, min(0.98, y)))
    log_audit("UPDATE_EMAP_PIN", f"Cập nhật vị trí Camera #{cid} trên sơ đồ mặt bằng")
    return {"ok": True}


# ================= V3.0 ENTERPRISE: ONVIF, ATTENDANCE, AI PACK, GO2RTC, RBAC =================

@app.post("/api/cameras/discover")
def api_discover_cameras():
    cams = discover_lan_cameras(scan_subnet=True)
    return {"ok": True, "cameras": cams, "count": len(cams)}


@app.get("/api/attendance")
def api_list_attendance(date: str | None = Query(None)):
    rows = list_attendance(date)
    staff_total = sum(1 for p in list_known_persons(include_embeddings=False) if p.get("category") != "blacklist")
    on_time = sum(1 for r in rows if r["status"] == "Đúng giờ")
    late = sum(1 for r in rows if r["status"] != "Đúng giờ")
    return {
        "date": date or datetime.now().strftime("%Y-%m-%d"),
        "records": rows,
        "summary": {
            "staff_total": staff_total,
            "present": len(rows),
            "on_time": on_time,
            "late": late,
            "absent": max(0, staff_total - len(rows)),
        },
    }


@app.get("/api/attendance/export")
def api_export_attendance(month: str | None = Query(None)):
    ym = month or datetime.now().strftime("%Y-%m")
    rows = list_attendance_month(ym)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Ngày", "Họ và tên", "Chức vụ", "Giờ vào đầu tiên", "Giờ ra gần nhất", "Số lần nhận diện", "Camera", "Trạng thái"])
    for r in rows:
        writer.writerow([r["work_date"], r["person_name"], r["role"], r["first_in"], r["last_out"], r["check_count"], r["camera_name"], r["status"]])
    content = ("\ufeff" + buf.getvalue()).encode("utf-8")
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="ictc_cham_cong_{ym}.csv"'},
    )


@app.get("/api/ai-pack/status")
def api_ai_pack_status():
    st = get_ai_pack_status()
    st["active_engine"] = vision_engine.mode
    return st


@app.post("/api/ai-pack/download", dependencies=[Depends(require_admin)])
def api_download_ai_pack():
    download_ai_pack_async(on_complete=vision_engine.reload_models)
    log_audit("DOWNLOAD_AI_PACK", "Bắt đầu tải gói AI Tăng tốc YuNet + SFace ONNX")
    return {"ok": True}


@app.get("/api/go2rtc/status")
def api_go2rtc_status():
    return get_go2rtc_status()


@app.post("/api/go2rtc/download", dependencies=[Depends(require_admin)])
def api_go2rtc_download():
    download_go2rtc_async(list_cameras)
    log_audit("DOWNLOAD_GO2RTC", "Tải & kích hoạt go2rtc WebRTC Streaming Hub")
    return {"ok": True}


@app.post("/api/go2rtc/start")
def api_go2rtc_start():
    ok, msg = sync_and_start_go2rtc(list_cameras())
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True, "message": msg}


@app.post("/api/voice/broadcast")
def api_voice_broadcast(payload: dict):
    text = (payload.get("text") or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Vui lòng nhập nội dung cảnh báo giọng nói.")
    speak_vietnamese_async(text)
    log_audit("VOICE_BROADCAST", f"Phát giọng nói cảnh báo: {text[:80]}")
    return {"ok": True}


@app.get("/api/auth/status")
def api_auth_status(x_ictc_token: str | None = Header(default=None)):
    return {
        "pin_enabled": is_pin_lock_enabled(),
        "role": get_session_role(x_ictc_token),
    }


@app.post("/api/auth/login")
def api_auth_login(payload: dict):
    ok, res = verify_and_login(payload.get("pin", ""))
    if not ok:
        code = 429 if res.get("locked_out") else 401
        raise HTTPException(status_code=code, detail=res.get("error", "Sai mã PIN!"))
    log_audit("LOGIN", f"Đăng nhập vai trò {res['label']}", actor=res["label"], role=res["role"])
    return {"ok": True, **res}


# ================= V3.3.0: WI-FI CSI RADAR & SENSOR FUSION =================

@app.get("/api/wifi-csi/status")
def api_wifi_csi_status():
    return wifi_csi.get_status()


@app.get("/api/wifi-csi/ports")
def api_wifi_csi_ports():
    return {"ports": list_serial_ports()}


@app.post("/api/wifi-csi/config", dependencies=[Depends(require_admin)])
def api_wifi_csi_config(payload: dict):
    mode = payload.get("mode")
    com_port = payload.get("com_port")
    sim_scenario = payload.get("sim_scenario")
    alert_enabled = payload.get("alert_enabled")

    wifi_csi.configure(mode=mode, com_port=com_port, sim_scenario=sim_scenario)
    env_updates = {}
    if mode in ("off", "serial", "webhook", "simulator"):
        env_updates["WIFI_CSI_MODE"] = mode
    if com_port is not None:
        env_updates["WIFI_CSI_COM_PORT"] = str(com_port).strip()
    if alert_enabled is not None:
        env_updates["WIFI_CSI_ALERT_ENABLED"] = bool(alert_enabled)
    if env_updates:
        settings.save_to_env(env_updates)
    log_audit("WIFI_CSI_CONFIG", f"Cấu hình Radar Wi-Fi CSI: mode={wifi_csi.mode}, port={wifi_csi.com_port}")
    return {"ok": True, "status": wifi_csi.get_status()}


@app.post("/api/wifi-csi/calibrate", dependencies=[Depends(require_admin)])
def api_wifi_csi_calibrate(payload: dict | None = None):
    secs = int((payload or {}).get("seconds", 10))
    wifi_csi.start_calibration(seconds=secs)
    log_audit("WIFI_CSI_CALIBRATE", f"Bắt đầu hiệu chuẩn nền phòng trống Wi-Fi CSI ({secs}s)")
    return {"ok": True, "seconds": secs}


@app.post("/api/wifi-csi/ingest")
def api_wifi_csi_ingest(payload: dict):
    """Nhan goi CSI_DATA hoac mang amplitudes tu mach ESP32-S3 qua mang LAN."""
    node_id = str(payload.get("node_id") or "esp32-lan").strip()
    raw_line = payload.get("csi_line")
    if raw_line:
        ok = wifi_csi.ingest_raw_line(str(raw_line), node_id=node_id)
        if not ok:
            raise HTTPException(status_code=400, detail="Chuỗi CSI_DATA không hợp lệ.")
        return {"ok": True, "state": wifi_csi.presence_state, "motion_index": wifi_csi.motion_index}

    amps = payload.get("amplitudes")
    if isinstance(amps, list) and len(amps) >= 8:
        arr = np.array([float(x) for x in amps], dtype=np.float32)
        wifi_csi.ingest_amplitudes(arr, rssi=int(payload.get("rssi", -55)), node_id=node_id)
        return {"ok": True, "state": wifi_csi.presence_state, "motion_index": wifi_csi.motion_index}

    raise HTTPException(status_code=400, detail="Thiếu trường csi_line hoặc amplitudes (>= 8 phần tử).")


SECRET_KEYS = ("ZALO_ACCESS_TOKEN", "TELEGRAM_BOT_TOKEN", "VLM_API_KEY", "ICTC_WEBHOOK_SECRET")
SECRET_MASK = "••••••••"


@app.get("/api/settings", dependencies=[Depends(require_admin)])
def api_get_settings():
    data = settings.to_dict()
    for k in SECRET_KEYS:
        if data.get(k):
            data[k] = SECRET_MASK
    return data


@app.post("/api/settings", dependencies=[Depends(require_admin)])
def api_save_settings(payload: dict):
    old_src = str(settings.camera_source)
    old_name = settings.camera_name
    old_res = settings.camera_resolution
    old_fps = settings.camera_target_fps
    clean = dict(payload)
    for k in SECRET_KEYS:
        if clean.get(k) == SECRET_MASK:
            clean.pop(k, None)
    if clean.get("ADMIN_PIN") and not str(clean["ADMIN_PIN"]).startswith("pbkdf2$"):
        clean["ADMIN_PIN"] = hash_pin(str(clean["ADMIN_PIN"]))
    if clean.get("GUARD_PIN") and not str(clean["GUARD_PIN"]).startswith("pbkdf2$"):
        clean["GUARD_PIN"] = hash_pin(str(clean["GUARD_PIN"]))
    settings.save_to_env(clean)
    cams = list_cameras()
    if cams and (str(settings.camera_source) != old_src or settings.camera_name != old_name):
        update_camera(cams[0]["id"], {"source": str(settings.camera_source), "name": settings.camera_name})
        camera_manager.sync_from_db()
    elif settings.camera_resolution != old_res or settings.camera_target_fps != old_fps:
        camera_manager.restart_all()
    log_audit("SAVE_SETTINGS", "Cập nhật cấu hình hệ thống & chất lượng camera")
    return {"ok": True}


if __name__ == "__main__":
    uvicorn.run(app, host=settings.host, port=settings.port)
