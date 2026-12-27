"""
ICTC Camera An Ninh 2.0 — Ung dung Desktop Windows doc lap:
- Mo cua so Desktop chuyen nghiep bang pywebview (fallback mo trinh duyet neu chua cai pywebview).
- Chay ngam voi bieu tuong sac net duoi System Tray (pystray).
- Bat Popup Canh bao goc phai duoi man hinh Windows khi phat hien Nguoi la / Gia mao
  kem anh phong to khuon mat va 2 nut thao tac nhanh: [Dinh danh Nguoi quen] & [Bo qua 15 phut].
"""

import queue
import sys
import threading
import time
import webbrowser
from pathlib import Path

import requests
import uvicorn
from PIL import Image, ImageDraw

from app.config import ASSETS_DIR, settings
import main as server_main

ICON_PATH = ASSETS_DIR / "ictc_cam.ico"
SERVER_URL = f"http://{settings.host}:{settings.port}"
_popup_queue: queue.Queue = queue.Queue()


def ensure_app_icon() -> Path:
    if ICON_PATH.exists():
        return ICON_PATH
    img = Image.new("RGBA", (256, 256), (15, 23, 42, 255))
    draw = ImageDraw.Draw(img)
    # Khien an ninh ICTC mau xanh cong nghe
    draw.rounded_rectangle([12, 12, 244, 244], radius=48, fill=(15, 23, 42, 255), outline=(56, 189, 248, 255), width=10)
    draw.polygon([(128, 38), (206, 70), (206, 134), (128, 214), (50, 134), (50, 70)], fill=(34, 197, 94, 235))
    draw.ellipse([96, 86, 160, 150], fill=(15, 23, 42, 255))
    draw.ellipse([112, 102, 144, 134], fill=(56, 189, 248, 255))
    img.save(str(ICON_PATH), format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return ICON_PATH


def _show_windows_popup(ev: dict):
    try:
        import tkinter as tk
        from PIL import ImageTk

        root = tk.Tk()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.configure(bg="#111a2e")

        w, h = 390, 175
        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        root.geometry(f"{w}x{h}+{sw - w - 18}+{sh - h - 54}")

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
                    requests.post(f"{SERVER_URL}/api/events/{ev['event_id']}/enroll", json={"name": val, "category": "staff"}, timeout=5)
                except Exception:
                    pass
                root.destroy()

        def do_snooze():
            try:
                requests.post(f"{SERVER_URL}/api/cameras/{ev.get('camera_id', 1)}/snooze", json={"minutes": 15}, timeout=5)
            except Exception:
                pass
            root.destroy()

        tk.Button(btns, text="Định danh Người quen", command=do_enroll, bg="#22c55e", fg="#052e16", font=("Segoe UI", 8, "bold"), relief="flat", padx=8, pady=4, cursor="hand2").pack(side="left")
        tk.Button(btns, text="Bỏ qua 15 phút", command=do_snooze, bg="#334155", fg="#f8fafc", font=("Segoe UI", 8), relief="flat", padx=8, pady=4, cursor="hand2").pack(side="right")

        root.after(18000, root.destroy)
        root.mainloop()
    except Exception:
        pass


def _popup_dispatcher_loop():
    while True:
        ev = _popup_queue.get()
        _show_windows_popup(ev)


def _start_server():
    uvicorn.run(server_main.app, host=settings.host, port=settings.port, log_level="warning")


def _start_tray(open_cb, quit_cb):
    try:
        import pystray
        icon_img = Image.open(ensure_app_icon())
        menu = pystray.Menu(
            pystray.MenuItem("Mở Trung tâm Giám sát ICTC", lambda: open_cb(), default=True),
            pystray.MenuItem("Tạm ngưng cảnh báo 15 phút", lambda: requests.post(f"{SERVER_URL}/api/snooze-all", json={"minutes": 15}, timeout=3)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Thoát hệ thống", lambda icon: (icon.stop(), quit_cb())),
        )
        tray = pystray.Icon("ICTC_AI_Guard", icon_img, "ICTC Camera An Ninh AI 2.0", menu)
        threading.Thread(target=tray.run, daemon=True).start()
        return tray
    except Exception:
        return None


def main():
    ensure_app_icon()
    server_main.register_desktop_alert_listener(lambda ev: _popup_queue.put(ev))
    threading.Thread(target=_popup_dispatcher_loop, daemon=True).start()
    threading.Thread(target=_start_server, daemon=True).start()

    # Doi server san sang
    for _ in range(30):
        try:
            if requests.get(f"{SERVER_URL}/api/status", timeout=1).ok:
                break
        except Exception:
            time.sleep(0.3)

    try:
        import webview

        window = webview.create_window(
            "ICTC Camera An Ninh — AI Surveillance Command Center 2.0",
            SERVER_URL,
            width=1360,
            height=840,
            min_size=(1024, 680),
        )
        _start_tray(open_cb=lambda: window.show(), quit_cb=lambda: (window.destroy(), sys.exit(0)))
        webview.start()
    except Exception:
        print(f"[ICTC Desktop] pywebview chua san sang, mo giao dien tren trinh duyet: {SERVER_URL}")
        _start_tray(open_cb=lambda: webbrowser.open(SERVER_URL), quit_cb=lambda: sys.exit(0))
        webbrowser.open(SERVER_URL)
        try:
            while True:
                time.sleep(1.0)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
