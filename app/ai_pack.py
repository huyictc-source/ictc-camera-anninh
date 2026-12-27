"""
AI Pack 1-Click Downloader (OpenCV Zoo YuNet + SFace ONNX):
- Tai 2 mo hinh Deep Learning chinh hang OpenCV Zoo vao DATA_DIR/models/ (~38 MB):
  1. face_detection_yunet_2023mar.onnx (~230 KB): Phat hien khuon mat goc nghieng & thieu sang cuc tot.
  2. face_recognition_sface_2021dec.onnx (~37 MB): Trich xuat vector khuon mat 128-D do chinh xac >99%.
- Chay thuan tren OpenCV 4.x (cv2.FaceDetectorYN + cv2.FaceRecognizerSF), KHONG can cai them Python hay C++!
"""

import threading
from pathlib import Path
import requests
from app.config import MODELS_DIR

YUNET_FILE = MODELS_DIR / "face_detection_yunet_2023mar.onnx"
SFACE_FILE = MODELS_DIR / "face_recognition_sface_2021dec.onnx"

MODEL_URLS = [
    (
        YUNET_FILE,
        "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
        "YuNet Face Detector",
    ),
    (
        SFACE_FILE,
        "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx",
        "SFace Deep Recognizer",
    ),
]

_pack_state = {"status": "idle", "progress": 0, "message": ""}
_pack_lock = threading.Lock()


def is_ai_pack_installed() -> bool:
    return YUNET_FILE.exists() and YUNET_FILE.stat().st_size > 100_000 and SFACE_FILE.exists() and SFACE_FILE.stat().st_size > 10_000_000


def get_ai_pack_status() -> dict:
    with _pack_lock:
        st = dict(_pack_state)
    st["installed"] = is_ai_pack_installed()
    st["models_dir"] = str(MODELS_DIR)
    return st


def download_ai_pack_async(on_complete=None):
    def _worker():
        MODELS_DIR.mkdir(parents=True, exist_ok=True)
        with _pack_lock:
            _pack_state.update({"status": "downloading", "progress": 2, "message": "Đang kết nối tải gói AI Tăng tốc (YuNet + SFace)..."})
        try:
            total_steps = len(MODEL_URLS)
            for idx, (dest, url, label) in enumerate(MODEL_URLS):
                base_pct = int((idx / total_steps) * 100)
                span = int(100 / total_steps)
                with _pack_lock:
                    _pack_state["message"] = f"Đang tải {label}..."
                tmp = dest.with_suffix(".tmp")
                with requests.get(url, stream=True, timeout=30) as r:
                    r.raise_for_status()
                    total = int(r.headers.get("content-length", 0))
                    done = 0
                    with open(tmp, "wb") as f:
                        for chunk in r.iter_content(chunk_size=131072):
                            if not chunk:
                                continue
                            f.write(chunk)
                            done += len(chunk)
                            sub = int((done / total) * span) if total > 0 else span // 2
                            with _pack_lock:
                                _pack_state["progress"] = min(99, base_pct + sub)
                tmp.replace(dest)

            with _pack_lock:
                _pack_state.update({"status": "done", "progress": 100, "message": "Đã tải & kích hoạt gói AI Tăng tốc (YuNet + SFace >99%)!"})
            if on_complete:
                try:
                    on_complete()
                except Exception:
                    pass
        except Exception as e:
            with _pack_lock:
                _pack_state.update({"status": "error", "message": f"Lỗi tải gói AI: {e}"})

    threading.Thread(target=_worker, daemon=True).start()
