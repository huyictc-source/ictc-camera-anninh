"""
RBAC & PIN Lock Security cho ICTC Command Center 3.0:
- 2 vai tro: 'admin' (toan quyen) va 'guard' (Truc ban / Bao ve: xem Live, xac nhan su kien, bat coi, khong xoa du lieu/cau hinh).
- Khi chua dat ADMIN_PIN (mac dinh luc moi cai), he thong mo san quyen Admin de de su dung.
"""

import hashlib
import secrets
import time
from fastapi import Header, HTTPException
from app.config import settings

# token -> {"role": "admin" | "guard", "created": float}
_sessions: dict[str, dict] = {}


def _hash_pin(pin: str) -> str:
    return hashlib.sha256(f"ictc_pin::{pin.strip()}".encode("utf-8")).hexdigest()


def is_pin_lock_enabled() -> bool:
    return bool(settings.admin_pin)


def verify_and_login(pin: str) -> tuple[bool, dict]:
    p = (pin or "").strip()
    if not settings.admin_pin:
        token = secrets.token_hex(24)
        _sessions[token] = {"role": "admin", "created": time.time()}
        return True, {"token": token, "role": "admin", "label": "Quản trị viên (Admin)"}

    if p == settings.admin_pin:
        token = secrets.token_hex(24)
        _sessions[token] = {"role": "admin", "created": time.time()}
        return True, {"token": token, "role": "admin", "label": "Quản trị viên (Admin)"}

    if settings.guard_pin and p == settings.guard_pin:
        token = secrets.token_hex(24)
        _sessions[token] = {"role": "guard", "created": time.time()}
        return True, {"token": token, "role": "guard", "label": "Trực ban / Bảo vệ"}

    return False, {"error": "Mã PIN không chính xác!"}


def get_session_role(x_ictc_token: str | None = None) -> str:
    if not settings.admin_pin:
        return "admin"
    if not x_ictc_token or x_ictc_token not in _sessions:
        return "locked"
    return _sessions[x_ictc_token]["role"]


def require_admin(x_ictc_token: str | None = Header(default=None)):
    role = get_session_role(x_ictc_token)
    if role != "admin":
        raise HTTPException(
            status_code=403,
            detail="Thao tác này yêu cầu quyền Quản trị viên (Admin). Vui lòng mở khóa bằng mã PIN Admin!",
        )
    return role
