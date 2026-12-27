"""
ICTC Camera An Ninh AI — Ung dung Desktop Windows doc lap:
- Tu dong xu ly sys.stdout/stderr = None khi dong goi PyInstaller --noconsole.
- Khoi dong FastAPI server an toan (log_config=None), tu kiem tra cong san sang truoc khi mo cua so.
- Mo cua so Desktop bang pywebview + System Tray (pystray) + Popup Canh bao goc man hinh Windows.
"""

import os
import queue
import socket
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path

# 1. Bat buoc: Chuyen huong stdout/stderr vao file log truoc khi import uvicorn/fastapi
#    de tranh loi "'NoneType' object has no attribute 'isatty'" khi build --noconsole!
if getattr(sys, "frozen", False):
    _base = Path(sys.executable).resolve().parent
else:
    _base = Path(__file__).resolve().parent
_log_dir = _base / "data"
_log_dir.mkdir(parents=True, exist_ok=True)
_log_file = _log_dir / "app.log"

if sys.stdout is None:
    sys.stdout = open(_log_file, "a", encoding="utf-8", buffering=1)
if sys.stderr is None:
    sys.stderr = open(_log_file, "a", encoding="utf-8", buffering=1)

import requests
import uvicorn
from PIL import Image, ImageDraw

from app.config import ASSETS_DIR, settings
from app.version import APP_VERSION
import main as server_main

ICON_PATH = ASSETS_DIR / "ictc_cam.ico"
_popup_queue: queue.Queue = queue.Queue()
_server_error: str = ""
_active_port: int = settings.port


def _find_available_port(host: str, preferred: int) -> int:
    for port in (preferred, preferred + 1, preferred + 2, preferred + 10):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    return preferred


def ensure_app_icon() -> Path:
    if ICON_PATH.exists():
        return ICON_PATH
    target = _base / "assets" / "ictc_cam.ico"
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        return target
    img = Image.new("RGBA", (256, 256), (15, 23, 42, 255))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([12, 12, 244, 244], radius=48, fill=(15, 23, 42, 255), outline=(56, 189, 248, 255), width=10)
    draw.polygon([(128, 38), (206, 70), (206, 134), (128, 214), (50, 134), (50, 70)], fill=(34, 197, 94, 235))
    draw.ellipse([96, 86, 160, 150], fill=(15, 23, 42, 255))
    draw.ellipse([112, 102, 144, 134], fill=(56, 189, 248, 255))
    img.save(str(target), format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return target


def _show_windows_popup(ev: dict, server_url: str):
    try:
        import tkinter as tk
        from PIL import ImageTk

        root = tk.Tk()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.configure(bg="#111a2e")

        w, h = 420, 188
        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        root.geometry(f"{w}x{h}+{max(10, sw - w - 24)}+{max(10, sh - h - 68)}")

        border = tk.Frame(root, bg="#ef4444", padx=2, pady=2)
        border.pack(fill="both", expand=True)
        card = tk.Frame(border, bg="#111a2e", padx=12, pady=10)
        card.pack(fill="both", expand=True)

        top = tk.Frame(card, bg="#111a2e")
        top.pack(fill="x")
        title_txt = "CẢNH BÁO GIẢ MẠO (SPOOF)" if ev.get("event_type") == "spoofing" else "CẢNH BÁO PHÁT HIỆN NGƯỜI LẠ"
        tk.Label(top, text=title_txt, fg="#fca5a5", bg="#111a2e", font=("Segoe UI", 10, "bold")).pack(side="left")
        tk.Button(top, text="✕", command=root.destroy, fg="#94a3b8", bg="#111a2e", bd=0, cursor="hand2").pack(side="right")

        body = tk.Frame(card, bg="#111a2e")
        body.pack(fill="both", expand=True, pady=(6, 6))

        crop_path = ev.get("face_crop_path") or ev.get("snapshot_path")
        if crop_path and Path(crop_path).exists():
            im = Image.open(crop_path).resize((86, 86))
            photo = ImageTk.PhotoImage(im)
            lbl_img = tk.Label(body, image=photo, bg="#0f172a")
            lbl_img.image = photo
            lbl_img.pack(side="left", padx=(0, 10))

        info = tk.Frame(body, bg="#111a2e")
        info.pack(side="left", fill="both", expand=True)
        tk.Label(info, text=f"Khu vực: {ev.get('camera_name')}", fg="#f8fafc", bg="#111a2e", font=("Segoe UI", 9, "bold"), anchor="w").pack(fill="x")
        tk.Label(info, text=f"Đối tượng: {ev.get('person_name')} ({ev.get('similarity', 0)}%)", fg="#cbd5e1", bg="#111a2e", font=("Segoe UI", 9), anchor="w").pack(fill="x")

        name_entry = tk.Entry(info, bg="#0f172a", fg="#f8fafc", insertbackground="#f8fafc", relief="flat")
        name_entry.insert(0, "Nhập tên người quen...")
        name_entry.pack(fill="x", pady=(6, 0))

        btns = tk.Frame(card, bg="#111a2e")
        btns.pack(fill="x")

        def do_enroll():
            val = name_entry.get().strip()
            if val and val != "Nhập tên người quen...":
                try:
                    requests.post(f"{server_url}/api/events/{ev['event_id']}/enroll", json={"name": val, "category": "staff"}, timeout=5)
                except Exception:
                    pass
                root.destroy()

        def do_snooze():
            try:
                requests.post(f"{server_url}/api/cameras/{ev.get('camera_id', 1)}/snooze", json={"minutes": 15}, timeout=5)
            except Exception:
                pass
            root.destroy()

        tk.Button(btns, text="Định danh Người quen", command=do_enroll, bg="#22c55e", fg="#052e16", font=("Segoe UI", 8, "bold"), relief="flat", padx=8, pady=4, cursor="hand2").pack(side="left")
        tk.Button(btns, text="Bỏ qua 15 phút", command=do_snooze, bg="#334155", fg="#f8fafc", font=("Segoe UI", 8), relief="flat", padx=8, pady=4, cursor="hand2").pack(side="right")

        root.after(18000, root.destroy)
        root.mainloop()
    except Exception:
        pass


def _popup_dispatcher_loop(server_url: str):
    while True:
        ev = _popup_queue.get()
        _show_windows_popup(ev, server_url)


def _start_server(host: str, port: int):
    global _server_error
    try:
        config = uvicorn.Config(
            server_main.app,
            host=host,
            port=port,
            log_config=None,
            access_log=False,
        )
        server = uvicorn.Server(config)
        server.run()
    except Exception:
        _server_error = traceback.format_exc()
        try:
            with open(_log_file, "a", encoding="utf-8") as f:
                f.write(f"\n[SERVER_CRASH] {_server_error}\n")
        except Exception:
            pass


def _start_tray(server_url: str, open_cb, quit_cb):
    try:
        import pystray
        icon_img = Image.open(ensure_app_icon())
        menu = pystray.Menu(
            pystray.MenuItem("Mở Trung tâm Giám sát ICTC", lambda: open_cb(), default=True),
            pystray.MenuItem("Mở trên trình duyệt Web", lambda: webbrowser.open(server_url)),
            pystray.MenuItem("Tạm ngưng cảnh báo 15 phút", lambda: requests.post(f"{server_url}/api/snooze-all", json={"minutes": 15}, timeout=3)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Thoát hệ thống", lambda icon: (icon.stop(), quit_cb())),
        )
        tray = pystray.Icon("ICTC_AI_Guard", icon_img, f"ICTC Camera An Ninh AI v{APP_VERSION}", menu)
        threading.Thread(target=tray.run, daemon=True).start()
        return tray
    except Exception:
        return None


def main():
    global _active_port
    ensure_app_icon()
    _active_port = _find_available_port(settings.host, settings.port)
    server_url = f"http://{settings.host}:{_active_port}"

    server_main.register_desktop_alert_listener(lambda ev: _popup_queue.put(ev))
    threading.Thread(target=_popup_dispatcher_loop, args=(server_url,), daemon=True).start()
    threading.Thread(target=_start_server, args=(settings.host, _active_port), daemon=True).start()

    # Doi server san sang (toi da 15 giay)
    ready = False
    for _ in range(50):
        if _server_error:
            break
        try:
            if requests.get(f"{server_url}/api/status", timeout=1).ok:
                ready = True
                break
        except Exception:
            time.sleep(0.3)

    if not ready:
        try:
            with open(_log_file, "a", encoding="utf-8") as f:
                f.write(f"\n[STARTUP_TIMEOUT] Server chua phan hoi tai {server_url}. Error: {_server_error}\n")
        except Exception:
            pass

    try:
        import webview

        window = webview.create_window(
            f"ICTC Camera An Ninh AI — Command Center v{APP_VERSION} PRO",
            server_url,
            width=1360,
            height=840,
            min_size=(1024, 680),
        )
        _start_tray(server_url, open_cb=lambda: window.show(), quit_cb=lambda: (window.destroy(), os._exit(0)))
        webview.start()
    except Exception:
        _start_tray(server_url, open_cb=lambda: webbrowser.open(server_url), quit_cb=lambda: os._exit(0))
        webbrowser.open(server_url)
        try:
            while True:
                time.sleep(1.0)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
