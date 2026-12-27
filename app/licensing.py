"""
ICTC License Engine (Hardware-Bound Offline Cryptographic Licensing).
- Dinh danh may cung (HWID): ICTC-XXXX-XXXX lay tu Windows MachineGuid + Node.
- Dinh dang key: ICTC-<TIER>-<EXP>-<HWID8>-<SIG10>
  Vi du: ICTC-PRO-20271227-A1B2C3D4-9F8E7D6C5B
         ICTC-ENT-LIFE-A1B2C3D4-1A2B3C4D5E
- Ho tro goi dung thu 14 ngay (TRIAL) tu dong khi cai moi.
"""

import hashlib
import hmac
import json
import os
import platform
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from app.config import DATA_DIR

LICENSE_FILE = DATA_DIR / "license.json"
# Khoa bi mat ky so noi bo (co the override bang bien moi truong ICTC_LICENSE_SECRET khi build rieng)
_LICENSE_SECRET = os.getenv("ICTC_LICENSE_SECRET", "ICTC-SURVEILLANCE-PRO-2026-SIGNING-KEY-V2").encode("utf-8")

TIER_META = {
    "FREE": {"label": "Miễn phí (Cơ bản)", "max_cameras": 1, "features": ["basic_face"]},
    "TRIAL": {
        "label": "Dùng thử Pro (14 ngày)",
        "max_cameras": 4,
        "features": ["basic_face", "liveness", "roi", "loitering", "fire_smoke", "clips", "bots", "emap", "backup", "vlm"],
    },
    "PRO": {
        "label": "ICTC PRO",
        "max_cameras": 4,
        "features": ["basic_face", "liveness", "roi", "loitering", "fire_smoke", "clips", "bots", "backup"],
    },
    "ENT": {
        "label": "ICTC ENTERPRISE",
        "max_cameras": 64,
        "features": ["basic_face", "liveness", "roi", "loitering", "fire_smoke", "clips", "bots", "emap", "backup", "vlm", "rbac", "audit"],
    },
}


def get_machine_hwid() -> str:
    """Sinh ma phan cung on dinh dang ICTC-XXXX-XXXX (8 ky tu hex)."""
    raw_parts = [platform.node(), str(uuid.getnode())]
    if platform.system() == "Windows":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as k:
                guid, _ = winreg.QueryValueEx(k, "MachineGuid")
                raw_parts.insert(0, str(guid))
        except Exception:
            pass
    digest = hashlib.sha256("|".join(raw_parts).encode("utf-8")).hexdigest().upper()[:8]
    return f"ICTC-{digest[:4]}-{digest[4:8]}"


def _hwid_hex(hwid: str) -> str:
    return hwid.upper().replace("ICTC-", "").replace("-", "").strip()[:8]


def _sign_payload(tier: str, exp: str, hwid8: str) -> str:
    msg = f"{tier}|{exp}|{hwid8}".encode("utf-8")
    return hmac.new(_LICENSE_SECRET, msg, hashlib.sha256).hexdigest().upper()[:10]


def generate_license_key(hwid: str, tier: str = "PRO", days: int = 365) -> str:
    """Tao License Key hop le cho HWID cu the (days <= 0 nghia la LIFE - vinh vien)."""
    t = tier.upper().strip()
    if t == "ENTERPRISE":
        t = "ENT"
    if t not in ("PRO", "ENT"):
        raise ValueError("Tier phải là PRO hoặc ENT (ENTERPRISE).")
    exp = "LIFE" if days <= 0 else (datetime.now() + timedelta(days=days)).strftime("%Y%m%d")
    h8 = _hwid_hex(hwid)
    sig = _sign_payload(t, exp, h8)
    return f"ICTC-{t}-{exp}-{h8}-{sig}"


def verify_license_key(key: str, current_hwid: str | None = None) -> tuple[bool, dict]:
    clean = (key or "").strip().upper()
    parts = clean.split("-")
    if len(parts) != 5 or parts[0] != "ICTC":
        return False, {"error": "Định dạng License Key không hợp lệ (ICTC-TIER-EXP-HWID-SIG)."}

    _, tier, exp, h8, sig = parts
    if tier not in ("PRO", "ENT"):
        return False, {"error": "Gói bản quyền trong Key không hợp lệ."}

    my_h8 = _hwid_hex(current_hwid or get_machine_hwid())
    if h8 != my_h8 and h8 != "ALL00000":
        return False, {"error": f"License Key này không khớp với mã máy hiện tại ({get_machine_hwid()})."}

    expected_sig = _sign_payload(tier, exp, h8)
    if not hmac.compare_digest(sig, expected_sig):
        return False, {"error": "Chữ ký bản quyền không hợp lệ (Key bị sai hoặc giả mạo)."}

    expires_at = "Vĩnh viễn"
    days_left = 99999
    if exp != "LIFE":
        try:
            exp_dt = datetime.strptime(exp, "%Y%m%d")
            days_left = (exp_dt - datetime.now()).days + 1
            expires_at = exp_dt.strftime("%d/%m/%Y")
            if days_left <= 0:
                return False, {"error": f"License Key đã hết hạn vào ngày {expires_at}."}
        except ValueError:
            return False, {"error": "Ngày hết hạn trong Key không hợp lệ."}

    return True, {
        "tier": tier,
        "tier_label": TIER_META[tier]["label"],
        "expires_at": expires_at,
        "days_left": days_left,
        "key": clean,
    }


def _load_state() -> dict:
    if LICENSE_FILE.exists():
        try:
            return json.loads(LICENSE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    # Lan dau khoi dong: cap goi TRIAL 14 ngay
    state = {
        "trial_started": datetime.now().strftime("%Y-%m-%d"),
        "license_key": "",
        "activated_at": "",
    }
    LICENSE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return state


def get_license_status() -> dict:
    hwid = get_machine_hwid()
    st = _load_state()
    saved_key = st.get("license_key", "")

    if saved_key:
        ok, info = verify_license_key(saved_key, hwid)
        if ok:
            tier = info["tier"]
            return {
                "hwid": hwid,
                "active": True,
                "tier": tier,
                "tier_label": TIER_META[tier]["label"],
                "max_cameras": TIER_META[tier]["max_cameras"],
                "features": TIER_META[tier]["features"],
                "expires_at": info["expires_at"],
                "days_left": info["days_left"],
                "masked_key": f"{saved_key[:14]}...{saved_key[-6:]}",
                "message": f"Đã kích hoạt bản quyền {TIER_META[tier]['label']}.",
            }

    # Kiem tra Trial 14 ngay
    try:
        t0 = datetime.strptime(st.get("trial_started", datetime.now().strftime("%Y-%m-%d")), "%Y-%m-%d")
    except ValueError:
        t0 = datetime.now()
    trial_end = t0 + timedelta(days=14)
    days_left = (trial_end - datetime.now()).days + 1

    if days_left > 0:
        tier = "TRIAL"
        return {
            "hwid": hwid,
            "active": True,
            "tier": tier,
            "tier_label": TIER_META[tier]["label"],
            "max_cameras": TIER_META[tier]["max_cameras"],
            "features": TIER_META[tier]["features"],
            "expires_at": trial_end.strftime("%d/%m/%Y"),
            "days_left": days_left,
            "masked_key": "",
            "message": f"Đang dùng thử bản PRO (còn {days_left} ngày).",
        }

    tier = "FREE"
    return {
        "hwid": hwid,
        "active": False,
        "tier": tier,
        "tier_label": TIER_META[tier]["label"],
        "max_cameras": TIER_META[tier]["max_cameras"],
        "features": TIER_META[tier]["features"],
        "expires_at": "Hết hạn dùng thử",
        "days_left": 0,
        "masked_key": "",
        "message": "Đã hết hạn dùng thử 14 ngày. Nhập Key bản quyền ICTC để mở khóa toàn bộ tính năng.",
    }


def activate_license_key(key: str) -> tuple[bool, dict]:
    hwid = get_machine_hwid()
    ok, info = verify_license_key(key, hwid)
    if not ok:
        return False, info
    st = _load_state()
    st["license_key"] = info["key"]
    st["activated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    LICENSE_FILE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    return True, get_license_status()
