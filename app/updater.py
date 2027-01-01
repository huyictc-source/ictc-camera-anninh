import hashlib
import subprocess
import sys
import threading
from pathlib import Path
import requests

from app.config import UPDATES_DIR
from app.version import APP_VERSION, GITHUB_REPO

ALLOWED_RELEASE_PREFIX = f"https://github.com/{GITHUB_REPO}/releases/download/"
ALLOWED_CHECKSUM_PREFIX = f"https://github.com/{GITHUB_REPO}/releases/download/"


def is_trusted_update_url(url: str) -> bool:
    u = (url or "").strip()
    return u.startswith(ALLOWED_RELEASE_PREFIX) and ".." not in u

_update_state = {
    "status": "idle",  # idle | downloading | verifying | ready | installing | error
    "progress": 0,
    "downloaded_mb": 0.0,
    "total_mb": 0.0,
    "message": "",
    "file_path": "",
}
_update_lock = threading.Lock()


def _parse_ver(tag: str) -> tuple[int, ...]:
    clean = tag.strip().lstrip("vV").split("-")[0]
    parts = []
    for p in clean.split("."):
        try:
            parts.append(int(p))
        except ValueError:
            parts.append(0)
    return tuple(parts or [0])


def get_update_progress() -> dict:
    with _update_lock:
        return dict(_update_state)


def check_github_update() -> dict:
    url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
    try:
        resp = requests.get(
            url,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "ICTC-Camera-AI-Updater"},
            timeout=8,
        )
        if resp.status_code == 404:
            return {
                "ok": True,
                "current_version": APP_VERSION,
                "latest_version": APP_VERSION,
                "has_update": False,
                "message": "Đang sử dụng phiên bản mới nhất.",
                "release_url": f"https://github.com/{GITHUB_REPO}/releases",
                "download_url": "",
                "asset_name": "",
                "checksum_url": "",
                "release_notes": "",
            }
        if not resp.ok:
            return {
                "ok": False,
                "current_version": APP_VERSION,
                "latest_version": APP_VERSION,
                "has_update": False,
                "message": f"Không kiểm tra được bản cập nhật (HTTP {resp.status_code}).",
            }

        data = resp.json()
        latest_tag = data.get("tag_name", APP_VERSION)
        latest_clean = latest_tag.lstrip("vV")
        has_update = _parse_ver(latest_clean) > _parse_ver(APP_VERSION)

        exe_url = ""
        exe_name = ""
        zip_url = ""
        zip_name = ""
        checksum_url = ""
        for asset in data.get("assets", []):
            name = asset.get("name") or ""
            low = name.lower()
            dl = asset.get("browser_download_url", "")
            if low.endswith(".exe") and not exe_url:
                exe_url, exe_name = dl, name
            elif low.endswith(".zip") and not zip_url:
                zip_url, zip_name = dl, name
            elif "checksum" in low or low.endswith(".sha256"):
                checksum_url = dl

        download_url = exe_url or zip_url or data.get("html_url", "")
        asset_name = exe_name or zip_name

        return {
            "ok": True,
            "current_version": APP_VERSION,
            "latest_version": latest_clean,
            "has_update": has_update,
            "can_auto_install": bool(exe_url),
            "message": (
                f"Đã có phiên bản mới v{latest_clean}!"
                if has_update
                else f"Bạn đang dùng phiên bản mới nhất (v{APP_VERSION})."
            ),
            "release_url": data.get("html_url", f"https://github.com/{GITHUB_REPO}/releases"),
            "download_url": download_url,
            "asset_name": asset_name,
            "checksum_url": checksum_url,
            "release_notes": (data.get("body") or "")[:800],
            "published_at": data.get("published_at", ""),
        }
    except Exception as e:
        return {
            "ok": False,
            "current_version": APP_VERSION,
            "latest_version": APP_VERSION,
            "has_update": False,
            "message": f"Không thể kết nối máy chủ cập nhật: {e}",
        }


def _fetch_expected_sha256(checksum_url: str, asset_name: str) -> str:
    if not checksum_url:
        return ""
    try:
        r = requests.get(checksum_url, timeout=8)
        if not r.ok:
            return ""
        for line in r.text.splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and asset_name.lower() in parts[-1].lower():
                return parts[0].lower()
    except Exception:
        pass
    return ""


def start_download_and_install_async(download_url: str, asset_name: str = "", checksum_url: str = "", launch_installer: bool = True):
    if not is_trusted_update_url(download_url):
        raise ValueError("URL cập nhật không thuộc máy chủ phát hành chính thức của ICTC.")
    if checksum_url and not is_trusted_update_url(checksum_url):
        raise ValueError("URL checksum không hợp lệ.")

    def _worker():
        fname = asset_name or download_url.rstrip("/").split("/")[-1] or "ICTC_Update_Setup.exe"
        dest = UPDATES_DIR / fname
        with _update_lock:
            _update_state.update({
                "status": "downloading",
                "progress": 0,
                "downloaded_mb": 0.0,
                "total_mb": 0.0,
                "message": f"Đang tải {fname}...",
                "file_path": str(dest),
            })
        try:
            with requests.get(download_url, stream=True, timeout=30) as r:
                r.raise_for_status()
                total = int(r.headers.get("content-length", 0))
                downloaded = 0
                sha = hashlib.sha256()
                with open(dest, "wb") as f:
                    for chunk in r.iter_content(chunk_size=131072):
                        if not chunk:
                            continue
                        f.write(chunk)
                        sha.update(chunk)
                        downloaded += len(chunk)
                        pct = int((downloaded * 100) / total) if total > 0 else 50
                        with _update_lock:
                            _update_state["progress"] = min(99, pct)
                            _update_state["downloaded_mb"] = round(downloaded / (1024 * 1024), 1)
                            _update_state["total_mb"] = round(total / (1024 * 1024), 1)

            with _update_lock:
                _update_state["status"] = "verifying"
                _update_state["message"] = "Đang kiểm tra toàn vẹn SHA-256..."

            expected = _fetch_expected_sha256(checksum_url, fname)
            actual = sha.hexdigest().lower()
            if launch_installer and fname.lower().endswith(".exe") and not expected:
                dest.unlink(missing_ok=True)
                with _update_lock:
                    _update_state["status"] = "error"
                    _update_state["message"] = "Thiếu chữ ký SHA-256 (checksums.txt) — hủy cài đặt tự động để đảm bảo an toàn."
                return
            if expected and expected != actual:
                dest.unlink(missing_ok=True)
                with _update_lock:
                    _update_state["status"] = "error"
                    _update_state["message"] = "Lỗi kiểm tra SHA-256! File tải về không khớp chữ ký."
                return

            if launch_installer and sys.platform == "win32" and fname.lower().endswith(".exe"):
                with _update_lock:
                    _update_state["status"] = "installing"
                    _update_state["progress"] = 100
                    _update_state["message"] = "Đang khởi chạy trình cài đặt nâng cấp tự động..."
                subprocess.Popen([str(dest), "/VERYSILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"])
            else:
                with _update_lock:
                    _update_state["status"] = "ready"
                    _update_state["progress"] = 100
                    _update_state["message"] = f"Đã tải xong bản cập nhật tại {dest}"
        except Exception as e:
            with _update_lock:
                _update_state["status"] = "error"
                _update_state["message"] = f"Lỗi tải bản cập nhật: {e}"

    threading.Thread(target=_worker, daemon=True).start()
