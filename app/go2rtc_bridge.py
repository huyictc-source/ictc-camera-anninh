"""
go2rtc WebRTC Streaming Bridge cho He sinh thai ICTC:
- Quan ly binary go2rtc.exe tai DATA_DIR/bin/go2rtc.exe (hoac tai 1-Click tu GitHub Releases).
- Tu dong sinh file cau hinh go2rtc.yaml tu bang cameras trong SQLite.
- Cung cap cong WebRTC / MSE sieu muot (port 1984) de giam tai bang thong khi xem 4-9 camera HD
  va ho tro am thanh 2 chieu voi camera IP.
"""

import shutil
import subprocess
import threading
from pathlib import Path
import requests
from app.config import DATA_DIR

BIN_DIR = DATA_DIR / "bin"
BIN_DIR.mkdir(parents=True, exist_ok=True)
GO2RTC_EXE = BIN_DIR / "go2rtc.exe"
GO2RTC_CFG = BIN_DIR / "go2rtc.yaml"
GO2RTC_PORT = 1984

_proc: subprocess.Popen | None = None
_dl_state = {"status": "idle", "progress": 0, "message": ""}


def find_go2rtc_binary() -> Path | None:
    if GO2RTC_EXE.exists() and GO2RTC_EXE.stat().st_size > 1_000_000:
        return GO2RTC_EXE
    which = shutil.which("go2rtc")
    return Path(which) if which else None


def is_go2rtc_running() -> bool:
    try:
        r = requests.get(f"http://127.0.0.1:{GO2RTC_PORT}/api", timeout=1.5)
        return r.ok
    except Exception:
        return False


def get_go2rtc_status() -> dict:
    b = find_go2rtc_binary()
    running = is_go2rtc_running()
    return {
        "installed": b is not None,
        "running": running,
        "port": GO2RTC_PORT,
        "ui_url": f"http://127.0.0.1:{GO2RTC_PORT}",
        "download": dict(_dl_state),
    }


def sync_and_start_go2rtc(cameras: list[dict]) -> tuple[bool, str]:
    global _proc
    binary = find_go2rtc_binary()
    if not binary:
        return False, "Chưa cài đặt go2rtc.exe. Bấm 'Tải & Kích hoạt go2rtc WebRTC' trước."

    lines = [
        f"api:\n  listen: '127.0.0.1:{GO2RTC_PORT}'\n  origin: '*'\n",
        "streams:\n",
    ]
    for c in cameras:
        src = str(c.get("source") or "").strip()
        if src.lower().startswith(("rtsp://", "http://", "https://")):
            lines.append(f"  cam_{c['id']}: {src}\n")
    GO2RTC_CFG.write_text("".join(lines), encoding="utf-8")

    if _proc is not None and _proc.poll() is None:
        try:
            _proc.terminate()
            _proc.wait(timeout=3)
        except Exception:
            pass

    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        _proc = subprocess.Popen(
            [str(binary), "-config", str(GO2RTC_CFG)],
            cwd=str(BIN_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        return True, f"Đã khởi chạy go2rtc WebRTC tại cổng {GO2RTC_PORT}."
    except Exception as e:
        return False, f"Không khởi chạy được go2rtc: {e}"


def download_go2rtc_async(cameras_provider):
    def _worker():
        _dl_state.update({"status": "downloading", "progress": 5, "message": "Đang tìm bản go2rtc Windows mới nhất..."})
        try:
            rel = requests.get("https://api.github.com/repos/AlexxIT/go2rtc/releases/latest", timeout=10).json()
            dl_url = ""
            for a in rel.get("assets", []):
                name = (a.get("name") or "").lower()
                if "win64" in name and name.endswith(".zip"):
                    dl_url = a.get("browser_download_url", "")
                    break
            if not dl_url:
                raise RuntimeError("Không tìm thấy gói go2rtc_win64.zip trên GitHub.")
            zip_path = BIN_DIR / "go2rtc_win64.zip"
            with requests.get(dl_url, stream=True, timeout=30) as r:
                r.raise_for_status()
                total = int(r.headers.get("content-length", 0))
                done = 0
                with open(zip_path, "wb") as f:
                    for chunk in r.iter_content(chunk_size=131072):
                        if not chunk:
                            continue
                        f.write(chunk)
                        done += len(chunk)
                        if total > 0:
                            _dl_state["progress"] = min(95, int((done * 95) / total))
            import zipfile
            with zipfile.ZipFile(zip_path, "r") as zf:
                for member in zf.namelist():
                    if member.lower().endswith("go2rtc.exe"):
                        GO2RTC_EXE.write_bytes(zf.read(member))
                        break
            zip_path.unlink(missing_ok=True)
            ok, msg = sync_and_start_go2rtc(cameras_provider())
            _dl_state.update({"status": "done" if ok else "error", "progress": 100, "message": msg})
        except Exception as e:
            _dl_state.update({"status": "error", "message": f"Lỗi tải go2rtc: {e}"})

    threading.Thread(target=_worker, daemon=True).start()
