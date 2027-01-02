import base64
import hashlib
import hmac
import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

import requests

from app.config import settings
from app.tts_engine import speak_vietnamese_async
from app.vlm_analyzer import analyze_event_image


def build_alert_caption(
    event_id: int,
    track_id: int,
    camera_name: str,
    similarity_pct: float,
    event_type: str = "stranger",
    person_name: str = "Người lạ",
    liveness_pct: float = 100.0,
    ai_summary: str = "",
) -> str:
    now_str = datetime.now().strftime("%H:%M:%S %d/%m/%Y")
    if event_type == "tamper_fusion":
        title = "🚨 BÁO ĐỘNG ĐỎ (SENSOR FUSION): PHÁ HOẠI CAMERA + PHÁT HIỆN NGƯỜI BẰNG SÓNG WI-FI — ICTC AI"
        violation = f"{person_name} — Xác thực chéo 2 tầng (Camera + Sóng Wi-Fi CSI)!"
    elif event_type == "wifi_csi_motion":
        title = "📡 CẢNH BÁO SÓNG WI-FI CSI (GÓC KHUẤT / PHÒNG TỐI) — ICTC AI"
        violation = f"Radar Wi-Fi phát hiện chuyển động: {person_name}"
    elif event_type == "fall_detected":
        title = "🚑 CẢNH BÁO Y TẾ KHẨN CẤP: NGƯỜI NGẤT XỈU / TÉ NGÃ — ICTC AI"
        violation = f"{person_name} — Đề nghị hỗ trợ y tế ngay lập tức!"
    elif event_type == "pet_detected":
        title = "🐾 PHÁT HIỆN THÚ NUÔI / ĐỘNG VẬT — ICTC AI"
        violation = f"{person_name} xuất hiện trong khu vực giám sát"
    elif event_type == "phone_usage":
        title = "📱 GIÁM SÁT KỶ LUẬT CÔNG VỤ: DÙNG ĐIỆN THOẠI — ICTC AI"
        violation = f"{person_name} trong giờ làm việc"
    elif event_type == "sleeping_desk":
        title = "💤 GIÁM SÁT KỶ LUẬT CÔNG VỤ: NGHI NGỦ GỤC — ICTC AI"
        violation = f"{person_name} tại vị trí làm việc"
    elif event_type == "desk_absence":
        title = "🪑 GIÁM SÁT KỶ LUẬT CÔNG VỤ: RỜI VỊ TRÍ TRỰC — ICTC AI"
        violation = f"{person_name} tại khu vực bàn trực"
    elif event_type == "camera_tamper":
        title = "🛡️ CẢNH BÁO PHÁ HOẠI / MẤT TÍN HIỆU CAMERA — ICTC AI"
        violation = f"{person_name}"
    elif event_type == "fire_smoke":
        title = "🔥 CẢNH BÁO KHẨN CẤP: CHÁY / KHÓI SỚM — ICTC PCCC AI"
        violation = "Phát hiện dấu hiệu ngọn lửa hoặc khói bất thường tại khu vực giám sát!"
    elif event_type == "loitering":
        title = "🟣 CẢNH BÁO LẢNG VẢNG QUÁ THỜI GIAN — ICTC AI"
        violation = f"Đối tượng {person_name} đứng lảng vảng trong vùng cấm vượt ngưỡng cho phép"
    elif event_type == "person_no_face":
        title = "🟠 CẢNH BÁO NGƯỜI CHƯA LỘ MẶT (QUAY LƯNG/CHE MẶT) — ICTC AI"
        violation = "Phát hiện người đi vào vùng cấm nhưng không lộ khuôn mặt"
    elif event_type == "spoofing":
        title = "⚠️ CẢNH BÁO GIẢ MẠO KHUÔN MẶT (SPOOFING) — ICTC AI"
        violation = f"Phát hiện hành vi giơ ảnh/màn hình giả mạo (Liveness: {liveness_pct:.0f}%)"
    elif event_type == "blacklist":
        title = "🚨 CẢNH BÁO ĐỐI TƯỢNG DANH SÁCH ĐEN — ICTC AI"
        violation = f"Phát hiện đối tượng Blacklist: {person_name}"
    else:
        title = "🔴 CẢNH BÁO AN NINH PHÒNG — ICTC AI CAMERA"
        violation = "Phát hiện người lạ xâm nhập khu vực giám sát"

    vlm_line = f"\n🤖 Mô tả AI Vision: {ai_summary}" if ai_summary else ""
    return (
        f"{title}\n"
        f"Mã sự kiện: #{event_id} (Track #{track_id:02d}) | Camera: {camera_name}\n"
        f"Đối tượng: {person_name}\n"
        f"Nội dung: {violation}\n"
        f"Thời gian: {now_str} (GMT+7)\n"
        f"Độ tương đồng: {similarity_pct:.0f}% | Liveness: {liveness_pct:.0f}%{vlm_line}"
    )


def play_windows_alert_sound(siren: bool = False):
    if not settings.sound_alert_enabled and not siren:
        return
    try:
        import winsound
        if siren:
            for _ in range(3):
                winsound.Beep(1400, 220)
                winsound.Beep(950, 220)
        else:
            winsound.Beep(1100, 160)
            winsound.Beep(1450, 220)
    except Exception:
        pass


def send_telegram_alert(caption: str, image_path: Path, event_id: int = 0, camera_id: int = 1) -> tuple[bool, str]:
    if not settings.telegram_enabled or not settings.telegram_bot_token or not settings.telegram_chat_id:
        return False, "Telegram chưa bật"
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendPhoto"
    reply_markup = {
        "inline_keyboard": [
            [
                {"text": "Đã xử lý", "callback_data": f"ack:{event_id}"},
                {"text": "Bỏ qua 15 phút", "callback_data": f"snooze:{camera_id}:15"},
            ],
            [
                {"text": "Bật còi báo động", "callback_data": f"siren:{camera_id}"},
            ],
        ]
    }
    try:
        with open(image_path, "rb") as img_file:
            resp = requests.post(
                url,
                data={
                    "chat_id": settings.telegram_chat_id,
                    "caption": caption,
                    "reply_markup": json.dumps(reply_markup),
                },
                files={"photo": img_file},
                timeout=10,
            )
        if resp.ok:
            return True, "Telegram OK"
        return False, f"Telegram lỗi {resp.status_code}: {resp.text[:120]}"
    except Exception as e:
        return False, f"Telegram exception: {e}"


def send_zalo_bot_alert(caption: str, image_path: Path, event_id: int = 0, camera_id: int = 1) -> tuple[bool, str]:
    if not settings.zalo_enabled or not settings.zalo_bot_webhook_url:
        return False, "Zalo chưa bật"
    try:
        img_b64 = base64.b64encode(image_path.read_bytes()).decode("utf-8")
        headers = {"Content-Type": "application/json"}
        if settings.zalo_access_token:
            headers["access_token"] = settings.zalo_access_token
            headers["Authorization"] = f"Bearer {settings.zalo_access_token}"

        payload = {
            "recipient": {"user_id": settings.zalo_recipient_id},
            "chat_id": settings.zalo_recipient_id,
            "message": {"text": caption},
            "text": caption,
            "image_base64": img_b64,
            "event_type": "STRANGER_ALERT",
            "event_id": event_id,
            "camera_id": camera_id,
            "actions": [
                {"label": "Đã xử lý", "action": f"ack:{event_id}"},
                {"label": "Bỏ qua 15 phút", "action": f"snooze:{camera_id}:15"},
                {"label": "Bật còi", "action": f"siren:{camera_id}"},
            ],
        }
        resp = requests.post(settings.zalo_bot_webhook_url, json=payload, headers=headers, timeout=12)
        if resp.ok:
            return True, "Zalo OK"
        return False, f"Zalo lỗi {resp.status_code}: {resp.text[:120]}"
    except Exception as e:
        return False, f"Zalo exception: {e}"


def send_ictc_ecosystem_webhook(event_payload: dict) -> tuple[bool, str]:
    """Gui su kien JSON chuan hoa sang cac he thong khac trong He sinh thai ICTC."""
    if not settings.ictc_webhook_enabled or not settings.ictc_webhook_url:
        return False, "ICTC Webhook chưa bật"
    try:
        body = json.dumps(event_payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "X-ICTC-Source": "ICTC-Camera-AI-2.0",
        }
        if settings.ictc_webhook_secret:
            sig = hmac.new(settings.ictc_webhook_secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
            headers["X-ICTC-Signature"] = f"sha256={sig}"
        resp = requests.post(settings.ictc_webhook_url, data=body, headers=headers, timeout=8)
        if resp.ok:
            return True, "ICTC Webhook OK"
        return False, f"ICTC Webhook lỗi {resp.status_code}"
    except Exception as e:
        return False, f"ICTC Webhook exception: {e}"


def dispatch_alert_async(
    event_id: int,
    track_id: int,
    camera_name: str,
    similarity_pct: float,
    snapshot_path: Path,
    camera_id: int = 1,
    event_type: str = "stranger",
    person_name: str = "Người lạ",
    liveness_pct: float = 100.0,
    on_vlm_summary: Callable[[int, str], None] | None = None,
):
    def _worker():
        play_windows_alert_sound(siren=(event_type in ("blacklist", "fire_smoke", "loitering", "camera_tamper", "fall_detected", "tamper_fusion")))
        if event_type == "tamper_fusion":
            speak_vietnamese_async(f"Báo động đỏ khẩn cấp, phát hiện phá hoại camera kèm người đang di chuyển qua sóng wi fi tại {camera_name}")
        elif event_type == "wifi_csi_motion":
            speak_vietnamese_async(f"Cảnh báo sóng wi fi phát hiện có người di chuyển ở khu vực góc khuất {camera_name}")
        elif event_type == "fall_detected":
            speak_vietnamese_async(f"Cảnh báo khẩn cấp, phát hiện có người ngất xỉu hoặc té ngã tại {camera_name}, đề nghị hỗ trợ ngay")
        elif event_type == "pet_detected":
            speak_vietnamese_async(f"Thông báo, phát hiện thú nuôi tại {camera_name}")
        elif event_type == "phone_usage":
            speak_vietnamese_async(f"Nhắc nhở kỷ luật, phát hiện sử dụng điện thoại trong giờ làm việc tại {camera_name}")
        elif event_type == "sleeping_desk":
            speak_vietnamese_async(f"Nhắc nhở, phát hiện cán bộ có dấu hiệu ngủ gục tại {camera_name}")
        elif event_type == "desk_absence":
            speak_vietnamese_async(f"Thông báo, vị trí trực tại {camera_name} đang vắng người quá thời gian quy định")
        elif event_type == "camera_tamper":
            speak_vietnamese_async(f"Cảnh báo khẩn, camera bị che khuất hoặc mất tín hiệu tại {camera_name}")
        elif event_type == "fire_smoke":
            speak_vietnamese_async(f"Cảnh báo khẩn cấp, phát hiện dấu hiệu cháy hoặc khói tại {camera_name}")
        elif event_type == "loitering":
            speak_vietnamese_async(f"Cảnh báo, phát hiện đối tượng lảng vảng quá thời gian tại {camera_name}")
        elif event_type == "person_no_face":
            speak_vietnamese_async(f"Cảnh báo, phát hiện người chưa lộ mặt trong vùng cấm tại {camera_name}")
        elif event_type == "spoofing":
            speak_vietnamese_async(f"Cảnh báo giả mạo khuôn mặt tại {camera_name}")
        elif event_type == "blacklist":
            speak_vietnamese_async(f"Cảnh báo khẩn, phát hiện đối tượng danh sách đen tại {camera_name}")
        else:
            speak_vietnamese_async(f"Cảnh báo, phát hiện người lạ tại {camera_name}")

        ai_summary = ""
        if settings.vlm_enabled:
            ok, desc = analyze_event_image(snapshot_path, event_type=event_type, camera_name=camera_name)
            if ok:
                ai_summary = desc
                if on_vlm_summary:
                    try:
                        on_vlm_summary(event_id, ai_summary)
                    except Exception:
                        pass

        caption = build_alert_caption(
            event_id, track_id, camera_name, similarity_pct, event_type, person_name, liveness_pct, ai_summary=ai_summary
        )
        send_zalo_bot_alert(caption, snapshot_path, event_id=event_id, camera_id=camera_id)
        send_telegram_alert(caption, snapshot_path, event_id=event_id, camera_id=camera_id)
        send_ictc_ecosystem_webhook({
            "event_id": event_id,
            "camera_id": camera_id,
            "camera_name": camera_name,
            "track_id": track_id,
            "event_type": event_type,
            "person_name": person_name,
            "similarity": similarity_pct,
            "liveness_score": liveness_pct,
            "ai_summary": ai_summary,
            "timestamp": datetime.now().isoformat(),
        })

    threading.Thread(target=_worker, daemon=True).start()


class TelegramTwoWayWorker:
    """Lang nghe nut bam tuong tac 2 chieu tu Telegram Bot."""

    def __init__(
        self,
        on_ack: Callable[[int], None],
        on_snooze: Callable[[int, int], None],
        on_siren: Callable[[int], None],
    ):
        self.on_ack = on_ack
        self.on_snooze = on_snooze
        self.on_siren = on_siren
        self.offset = 0
        self.running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def _answer_callback(self, cb_id: str, text: str):
        try:
            requests.post(
                f"https://api.telegram.org/bot{settings.telegram_bot_token}/answerCallbackQuery",
                json={"callback_query_id": cb_id, "text": text, "show_alert": False},
                timeout=6,
            )
        except Exception:
            pass

    def _loop(self):
        while self.running:
            if not (settings.telegram_enabled and settings.telegram_polling_enabled and settings.telegram_bot_token):
                time.sleep(5.0)
                continue
            try:
                resp = requests.get(
                    f"https://api.telegram.org/bot{settings.telegram_bot_token}/getUpdates",
                    params={"offset": self.offset, "timeout": 20, "allowed_updates": '["callback_query"]'},
                    timeout=25,
                )
                if resp.ok:
                    for upd in resp.json().get("result", []):
                        self.offset = max(self.offset, upd["update_id"] + 1)
                        cb = upd.get("callback_query")
                        if not cb:
                            continue
                        data = cb.get("data", "")
                        parts = data.split(":")
                        if parts[0] == "ack" and len(parts) >= 2:
                            self.on_ack(int(parts[1]))
                            self._answer_callback(cb["id"], "Đã xác nhận xử lý sự kiện.")
                        elif parts[0] == "snooze" and len(parts) >= 3:
                            self.on_snooze(int(parts[1]), int(parts[2]))
                            self._answer_callback(cb["id"], f"Đã tạm ngưng cảnh báo {parts[2]} phút.")
                        elif parts[0] == "siren" and len(parts) >= 2:
                            self.on_siren(int(parts[1]))
                            self._answer_callback(cb["id"], "Đã kích hoạt còi báo động tại máy trực!")
            except Exception:
                time.sleep(4.0)
