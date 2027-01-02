import os
import sys
from pathlib import Path
from dotenv import load_dotenv

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
    BUNDLE_DIR = BASE_DIR

WEB_DIR = BUNDLE_DIR / "web"
ENV_PATH = BASE_DIR / ".env"
load_dotenv(ENV_PATH)


def _resolve_data_dir() -> Path:
    r"""
    Uu tien thu muc du lieu tren may do nguoi dung cau hinh (DATA_DIR trong .env).
    - Khi chay ban cai dat (.exe): mac dinh luu tai Documents\ICTC_Camera_Data de nguoi dung de mo/sao luu
      va tach biet hoan toan voi thu muc cai dat chuong trinh.
    - Khi chay ma nguon dev: mac dinh luu tai <project>\data (hoac DATA_DIR neu dat).
    """
    custom = os.getenv("DATA_DIR", "").strip()
    if custom:
        return Path(custom).expanduser().resolve()
    if getattr(sys, "frozen", False):
        docs = Path.home() / "Documents" / "ICTC_Camera_Data"
        return docs
    return BASE_DIR / "data"


DATA_DIR = _resolve_data_dir()
KNOWN_FACES_DIR = DATA_DIR / "known_faces"
SNAPSHOTS_DIR = DATA_DIR / "snapshots"
CLIPS_DIR = DATA_DIR / "clips"
EMAP_DIR = DATA_DIR / "emap"
UPDATES_DIR = DATA_DIR / "updates"
MODELS_DIR = DATA_DIR / "models"
TTS_CACHE_DIR = DATA_DIR / "tts_cache"
ASSETS_DIR = BUNDLE_DIR / "assets" if (BUNDLE_DIR / "assets").exists() else (BASE_DIR / "assets")
DB_PATH = DATA_DIR / "security.db"

for folder in (DATA_DIR, KNOWN_FACES_DIR, SNAPSHOTS_DIR, CLIPS_DIR, EMAP_DIR, UPDATES_DIR, MODELS_DIR, TTS_CACHE_DIR, BASE_DIR / "assets"):
    folder.mkdir(parents=True, exist_ok=True)


def _as_bool(val: str | None, default: bool = False) -> bool:
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


class Settings:
    def __init__(self):
        self.reload()

    def reload(self):
        load_dotenv(ENV_PATH, override=True)
        raw_src = os.getenv("CAMERA_SOURCE", "0").strip()
        self.camera_source = int(raw_src) if raw_src.isdigit() else raw_src
        self.camera_name = os.getenv("CAMERA_NAME", "Phòng làm việc")
        self.data_dir = str(DATA_DIR)

        # Camera Max Quality & Performance
        self.camera_resolution = os.getenv("CAMERA_RESOLUTION", "max_1080p").strip().lower()  # max_1080p | 720p | 480p
        self.camera_target_fps = int(os.getenv("CAMERA_TARGET_FPS", "30"))
        self.stream_jpeg_quality = int(os.getenv("STREAM_JPEG_QUALITY", "92"))
        self.camera_enhance_lowlight = _as_bool(os.getenv("CAMERA_ENHANCE_LOWLIGHT"), False)

        # AI & Recognition
        self.face_match_threshold = float(os.getenv("FACE_MATCH_THRESHOLD", "0.45"))
        self.alert_cooldown_seconds = int(os.getenv("ALERT_COOLDOWN_SECONDS", "30"))
        self.stranger_confirm_frames = int(os.getenv("STRANGER_CONFIRM_FRAMES", "4"))
        self.liveness_enabled = _as_bool(os.getenv("LIVENESS_ENABLED"), True)
        self.liveness_threshold = float(os.getenv("LIVENESS_THRESHOLD", "0.52"))
        self.yolo_enabled = _as_bool(os.getenv("YOLO_ENABLED"), True)
        self.ai_provider = os.getenv("AI_PROVIDER", "auto").strip().lower()

        # Advanced AI: Person No-Face, Loitering, Fire/Smoke, VLM Context
        self.person_no_face_enabled = _as_bool(os.getenv("PERSON_NO_FACE_ENABLED"), True)
        self.loitering_enabled = _as_bool(os.getenv("LOITERING_ENABLED"), True)
        self.loitering_seconds = int(os.getenv("LOITERING_SECONDS", "15"))
        self.fire_smoke_enabled = _as_bool(os.getenv("FIRE_SMOKE_ENABLED"), True)

        # Behavior & Workplace Compliance AI (v3.2.0)
        self.fall_detection_enabled = _as_bool(os.getenv("FALL_DETECTION_ENABLED"), True)
        self.fall_confirm_seconds = float(os.getenv("FALL_CONFIRM_SECONDS", "4.0"))
        self.pet_detection_enabled = _as_bool(os.getenv("PET_DETECTION_ENABLED"), True)
        self.phone_usage_enabled = _as_bool(os.getenv("PHONE_USAGE_ENABLED"), True)
        self.phone_alert_seconds = int(os.getenv("PHONE_ALERT_SECONDS", "10"))
        self.sleep_detection_enabled = _as_bool(os.getenv("SLEEP_DETECTION_ENABLED"), False)
        self.sleep_alert_seconds = int(os.getenv("SLEEP_ALERT_SECONDS", "60"))
        self.desk_absence_enabled = _as_bool(os.getenv("DESK_ABSENCE_ENABLED"), False)
        self.desk_absence_seconds = int(os.getenv("DESK_ABSENCE_SECONDS", "300"))

        self.vlm_enabled = _as_bool(os.getenv("VLM_ENABLED"), False)
        self.vlm_provider = os.getenv("VLM_PROVIDER", "gemini").strip().lower()
        self.vlm_api_key = os.getenv("VLM_API_KEY", "").strip()
        self.vlm_model = os.getenv("VLM_MODEL", "gemini-2.5-flash").strip()
        self.vlm_endpoint = os.getenv("VLM_ENDPOINT", "http://127.0.0.1:11434/v1/chat/completions").strip()

        # Alerting: Zalo
        self.zalo_enabled = _as_bool(os.getenv("ZALO_ENABLED"), False)
        self.zalo_bot_webhook_url = os.getenv("ZALO_BOT_WEBHOOK_URL", "").strip()
        self.zalo_access_token = os.getenv("ZALO_ACCESS_TOKEN", "").strip()
        self.zalo_recipient_id = os.getenv("ZALO_RECIPIENT_ID", "").strip()

        # Alerting: Telegram
        self.telegram_enabled = _as_bool(os.getenv("TELEGRAM_ENABLED"), False)
        self.telegram_bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        self.telegram_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        self.telegram_polling_enabled = _as_bool(os.getenv("TELEGRAM_POLLING_ENABLED"), False)

        # ICTC Ecosystem Integration
        self.ictc_webhook_enabled = _as_bool(os.getenv("ICTC_WEBHOOK_ENABLED"), False)
        self.ictc_webhook_url = os.getenv("ICTC_WEBHOOK_URL", "").strip()
        self.ictc_webhook_secret = os.getenv("ICTC_WEBHOOK_SECRET", "").strip()

        # Audio / TTS / Desktop Popup
        self.sound_alert_enabled = _as_bool(os.getenv("SOUND_ALERT_ENABLED"), True)
        self.tts_enabled = _as_bool(os.getenv("TTS_ENABLED"), True)
        self.tts_voice = os.getenv("TTS_VOICE", "vi-VN-NamMinhNeural").strip()
        self.desktop_popup_enabled = _as_bool(os.getenv("DESKTOP_POPUP_ENABLED"), True)

        # Wi-Fi Sensing (ESP32-S3 CSI Radar & Sensor Fusion)
        self.wifi_csi_mode = os.getenv("WIFI_CSI_MODE", "off").strip().lower()  # off | serial | webhook | simulator
        self.wifi_csi_com_port = os.getenv("WIFI_CSI_COM_PORT", "").strip()
        self.wifi_csi_alert_enabled = _as_bool(os.getenv("WIFI_CSI_ALERT_ENABLED"), False)

        # Storage Retention, PRO VMS, RBAC, Attendance & Server
        self.clip_recording_enabled = _as_bool(os.getenv("CLIP_RECORDING_ENABLED"), True)
        self.tamper_alert_enabled = _as_bool(os.getenv("TAMPER_ALERT_ENABLED"), True)
        self.attendance_enabled = _as_bool(os.getenv("ATTENDANCE_ENABLED"), True)
        self.work_start_time = os.getenv("WORK_START_TIME", "08:05").strip()
        self.admin_pin = os.getenv("ADMIN_PIN", "").strip()
        self.guard_pin = os.getenv("GUARD_PIN", "").strip()
        self.retention_days = int(os.getenv("RETENTION_DAYS", "30"))
        self.host = os.getenv("HOST", "127.0.0.1")
        self.port = int(os.getenv("PORT", "8090"))

    def to_dict(self) -> dict:
        return {
            "DATA_DIR": os.getenv("DATA_DIR", "").strip() or str(DATA_DIR),
            "CAMERA_SOURCE": str(self.camera_source),
            "CAMERA_NAME": self.camera_name,
            "CAMERA_RESOLUTION": self.camera_resolution,
            "CAMERA_TARGET_FPS": self.camera_target_fps,
            "STREAM_JPEG_QUALITY": self.stream_jpeg_quality,
            "CAMERA_ENHANCE_LOWLIGHT": self.camera_enhance_lowlight,
            "FACE_MATCH_THRESHOLD": self.face_match_threshold,
            "ALERT_COOLDOWN_SECONDS": self.alert_cooldown_seconds,
            "STRANGER_CONFIRM_FRAMES": self.stranger_confirm_frames,
            "LIVENESS_ENABLED": self.liveness_enabled,
            "LIVENESS_THRESHOLD": self.liveness_threshold,
            "YOLO_ENABLED": self.yolo_enabled,
            "AI_PROVIDER": self.ai_provider,
            "PERSON_NO_FACE_ENABLED": self.person_no_face_enabled,
            "LOITERING_ENABLED": self.loitering_enabled,
            "LOITERING_SECONDS": self.loitering_seconds,
            "FIRE_SMOKE_ENABLED": self.fire_smoke_enabled,
            "FALL_DETECTION_ENABLED": self.fall_detection_enabled,
            "FALL_CONFIRM_SECONDS": self.fall_confirm_seconds,
            "PET_DETECTION_ENABLED": self.pet_detection_enabled,
            "PHONE_USAGE_ENABLED": self.phone_usage_enabled,
            "PHONE_ALERT_SECONDS": self.phone_alert_seconds,
            "SLEEP_DETECTION_ENABLED": self.sleep_detection_enabled,
            "SLEEP_ALERT_SECONDS": self.sleep_alert_seconds,
            "DESK_ABSENCE_ENABLED": self.desk_absence_enabled,
            "DESK_ABSENCE_SECONDS": self.desk_absence_seconds,
            "VLM_ENABLED": self.vlm_enabled,
            "VLM_PROVIDER": self.vlm_provider,
            "VLM_API_KEY": self.vlm_api_key,
            "VLM_MODEL": self.vlm_model,
            "VLM_ENDPOINT": self.vlm_endpoint,
            "ZALO_ENABLED": self.zalo_enabled,
            "ZALO_BOT_WEBHOOK_URL": self.zalo_bot_webhook_url,
            "ZALO_ACCESS_TOKEN": self.zalo_access_token,
            "ZALO_RECIPIENT_ID": self.zalo_recipient_id,
            "TELEGRAM_ENABLED": self.telegram_enabled,
            "TELEGRAM_BOT_TOKEN": self.telegram_bot_token,
            "TELEGRAM_CHAT_ID": self.telegram_chat_id,
            "TELEGRAM_POLLING_ENABLED": self.telegram_polling_enabled,
            "ICTC_WEBHOOK_ENABLED": self.ictc_webhook_enabled,
            "ICTC_WEBHOOK_URL": self.ictc_webhook_url,
            "ICTC_WEBHOOK_SECRET": self.ictc_webhook_secret,
            "SOUND_ALERT_ENABLED": self.sound_alert_enabled,
            "TTS_ENABLED": self.tts_enabled,
            "TTS_VOICE": self.tts_voice,
            "DESKTOP_POPUP_ENABLED": self.desktop_popup_enabled,
            "WIFI_CSI_MODE": self.wifi_csi_mode,
            "WIFI_CSI_COM_PORT": self.wifi_csi_com_port,
            "WIFI_CSI_ALERT_ENABLED": self.wifi_csi_alert_enabled,
            "CLIP_RECORDING_ENABLED": self.clip_recording_enabled,
            "TAMPER_ALERT_ENABLED": self.tamper_alert_enabled,
            "ATTENDANCE_ENABLED": self.attendance_enabled,
            "WORK_START_TIME": self.work_start_time,
            "ADMIN_PIN_SET": bool(self.admin_pin),
            "GUARD_PIN_SET": bool(self.guard_pin),
            "RETENTION_DAYS": self.retention_days,
        }

    def save_to_env(self, updates: dict):
        current = {}
        if ENV_PATH.exists():
            for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
                if "=" in line and not line.strip().startswith("#"):
                    k, v = line.split("=", 1)
                    current[k.strip()] = v.strip()
        for k, v in updates.items():
            if isinstance(v, bool):
                current[k] = "true" if v else "false"
            else:
                current[k] = str(v)
        lines = [f"{k}={v}" for k, v in current.items()]
        ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.reload()


settings = Settings()
