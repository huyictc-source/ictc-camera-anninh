"""
Cong cu he thong Windows cho ICTC Camera An Ninh PRO:
1. Khoi dong cung Windows (Registry HKCU Run)
2. Sao luu & Khoi phuc 1-Click (.ictcbackup ZIP chua security.db + known_faces + .env + emap)
"""

import io
import os
import sys
import zipfile
from pathlib import Path

from app.config import BASE_DIR, DATA_DIR, DB_PATH, ENV_PATH, KNOWN_FACES_DIR

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_REG_NAME = "ICTC_Camera_AnNinh_AI"


def _get_launch_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    pyw = Path(sys.executable).with_name("pythonw.exe")
    runner = str(pyw) if pyw.exists() else sys.executable
    script = str(BASE_DIR / "desktop_app.py")
    return f'"{runner}" "{script}"'


def get_autostart_enabled() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, APP_REG_NAME)
            return bool(val)
    except Exception:
        return False


def set_autostart_enabled(enabled: bool) -> tuple[bool, str]:
    if sys.platform != "win32":
        return False, "Chỉ hỗ trợ trên Windows."
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as k:
            if enabled:
                winreg.SetValueEx(k, APP_REG_NAME, 0, winreg.REG_SZ, _get_launch_command())
                return True, "Đã bật khởi động cùng Windows."
            else:
                try:
                    winreg.DeleteValue(k, APP_REG_NAME)
                except FileNotFoundError:
                    pass
                return True, "Đã tắt khởi động cùng Windows."
    except Exception as e:
        return False, f"Lỗi cấu hình khởi động cùng Windows: {e}"


def create_backup_bytes() -> bytes:
    """Dong goi security.db, known_faces/, emap/, .env thanh file .ictcbackup (ZIP)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        if DB_PATH.exists():
            zf.write(DB_PATH, arcname="data/security.db")
        if ENV_PATH.exists():
            zf.write(ENV_PATH, arcname=".env")
        if KNOWN_FACES_DIR.exists():
            for f in KNOWN_FACES_DIR.glob("*"):
                if f.is_file():
                    zf.write(f, arcname=f"data/known_faces/{f.name}")
        emap_dir = DATA_DIR / "emap"
        if emap_dir.exists():
            for f in emap_dir.glob("*"):
                if f.is_file():
                    zf.write(f, arcname=f"data/emap/{f.name}")
    return buf.getvalue()


def restore_backup_bytes(raw_zip: bytes) -> tuple[bool, str]:
    try:
        with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
            names = zf.namelist()
            if "data/security.db" not in names and ".env" not in names:
                return False, "File sao lưu không đúng định dạng ICTC (.ictcbackup)."
            for member in names:
                # Bao mat chong Zip Slip
                if ".." in member or member.startswith("/") or member.startswith("\\"):
                    continue
                if member == ".env":
                    ENV_PATH.write_bytes(zf.read(member))
                elif member.startswith("data/"):
                    target = BASE_DIR / member
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(zf.read(member))
        return True, "Đã khôi phục toàn bộ dữ liệu khuôn mặt & cấu hình thành công!"
    except Exception as e:
        return False, f"Lỗi khôi phục file sao lưu: {e}"


def get_storage_stats() -> dict:
    """Thong ke dung luong thuc te cua thu muc du lieu tren may."""
    def _dir_size_mb(p: Path) -> float:
        if not p.exists():
            return 0.0
        total = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
        return round(total / (1024 * 1024), 2)

    return {
        "data_dir": str(DATA_DIR),
        "total_mb": _dir_size_mb(DATA_DIR),
        "snapshots_mb": _dir_size_mb(DATA_DIR / "snapshots"),
        "clips_mb": _dir_size_mb(DATA_DIR / "clips"),
        "known_faces_mb": _dir_size_mb(DATA_DIR / "known_faces"),
    }


def open_data_folder_in_explorer() -> tuple[bool, str]:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(DATA_DIR))
            return True, f"Đã mở thư mục dữ liệu: {DATA_DIR}"
        return False, "Chỉ hỗ trợ mở File Explorer trên Windows."
    except Exception as e:
        return False, f"Không mở được thư mục: {e}"
