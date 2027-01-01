"""
RBAC & PIN Lock Security cho ICTC Command Center 3.2.0:
- 2 vai tro: 'admin' (toan quyen) va 'guard' (Truc ban / Bao ve: chi xem Live, xac nhan su kien, bat coi).
- Ho tro luu PIN dang bam PBKDF2-HMAC-SHA256 (tuong thich nguoc PIN cu).
- Chong do mat khau (Rate Limit: khoa 60 giay sau 5 lan nhap sai lien tiep) + TTL phien 12 gio.
"""

import hashlib
import hmac
import secrets
import time
from fastapi import Header, HTTPException
from app.config import settings

SESSION_TTL_SECONDS = 12 * 3600
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_SECONDS = 60

# token -> {"role": "admin" | "guard", "created": float}
_sessions: dict[str, dict] = {}
_failed_attempts: int = 0
_lockout_until: float = 0.0


def hash_pin(pin: str) -> str:
    salt = secrets.token_hex(8)
    dk = hashlib.pbkdf2_hmac("sha256", pin.strip().encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return f"pbkdf2${salt}${dk}"


def _verify_pin_value(candidate: str, stored: str) -> bool:
    if not stored:
        return False
    c = (candidate or "").strip()
    if stored.startswith("pbkdf2$"):
        parts = stored.split("$")
        if len(parts) != 3:
            return False
        _, salt, expected_dk = parts
        dk = hashlib.pbkdf2_hmac("sha256", c.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
        return hmac.compare_digest(dk, expected_dk)
    return hmac.compare_digest(c, stored)


def is_pin_lock_enabled() -> bool:
    return bool(settings.admin_pin)


def reset_rate_limit():
    global _failed_attempts, _lockout_until
    _failed_attempts = 0
    _lockout_until = 0.0


def verify_and_login(pin: str) -> tuple[bool, dict]:
    global _failed_attempts, _lockout_until
    now = time.time()

    if not settings.admin_pin:
        token = secrets.token_hex(24)
        _sessions[token] = {"role": "admin", "created": now}
        return True, {"token": token, "role": "admin", "label": "Quản trị viên (Admin)"}

    if now < _lockout_until:
        wait_s = int(_lockout_until - now) + 1
        return False, {"error": f"Nhập sai PIN quá nhiều lần. Vui lòng thử lại sau {wait_s} giây.", "locked_out": True}

    if _verify_pin_value(pin, settings.admin_pin):
        reset_rate_limit()
        token = secrets.token_hex(24)
        _sessions[token] = {"role": "admin", "created": now}
        return True, {"token": token, "role": "admin", "label": "Quản trị viên (Admin)"}

    if settings.guard_pin and _verify_pin_value(pin, settings.guard_pin):
        reset_rate_limit()
        token = secrets.token_hex(24)
        _sessions[token] = {"role": "guard", "created": now}
        return True, {"token": token, "role": "guard", "label": "Trực ban / Bảo vệ"}

    _failed_attempts += 1
    if _failed_attempts >= MAX_FAILED_ATTEMPTS:
        _lockout_until = now + LOCKOUT_SECONDS
        _failed_attempts = 0
        return False, {"error": f"Đã nhập sai {MAX_FAILED_ATTEMPTS} lần! Hệ thống tạm khóa đăng nhập {LOCKOUT_SECONDS} giây.", "locked_out": True}

    rem = MAX_FAILED_ATTEMPTS - _failed_attempts
    return False, {"error": f"Mã PIN không chính xác! (Còn {rem} lần thử)"}


def get_session_role(x_ictc_token: str | None = None) -> str:
    if not settings.admin_pin:
        return "admin"
    if not x_ictc_token or x_ictc_token not in _sessions:
        return "locked"
    sess = _sessions[x_ictc_token]
    if time.time() - sess["created"] > SESSION_TTL_SECONDS:
        del _sessions[x_ictc_token]
        return "locked"
    return sess["role"]


def require_admin(x_ictc_token: str | None = Header(default=None)):
    role = get_session_role(x_ictc_token)
    if role != "admin":
        raise HTTPException(
            status_code=403,
            detail="Thao tác này yêu cầu quyền Quản trị viên (Admin). Vui lòng mở khóa bằng mã PIN Admin!",
        )
    return role
