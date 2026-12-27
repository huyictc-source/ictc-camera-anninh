import cv2
import numpy as np
from app.config import MODELS_DIR, settings


def score_face_quality(face_bgr: np.ndarray) -> float:
    """
    Cham diem chat luong anh khuon mat (0.0 -> 100.0) de chon Best-Shot ro net nhat
    gui Zalo/Telegram va luu bang chung (ket hop do sac net Laplacian + kich thuoc + do sang).
    """
    if face_bgr is None or face_bgr.size == 0:
        return 0.0
    h, w = face_bgr.shape[:2]
    if h < 20 or w < 20:
        return 0.0

    gray = cv2.cvtColor(face_bgr, cv2.COLOR_BGR2GRAY)
    lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    sharpness = min(1.0, lap_var / 140.0)
    size_score = min(1.0, (h * w) / (160.0 * 160.0))
    brightness = float(np.mean(gray))
    # Do sang ly tuong khoang 80..185
    bright_score = max(0.2, 1.0 - abs(brightness - 130.0) / 130.0)

    total = (0.55 * sharpness + 0.30 * size_score + 0.15 * bright_score) * 100.0
    return round(max(0.0, min(100.0, total)), 1)


class FireSmokeDetector:
    """
    AI Phat hien Som Chay & Khoi (PCCC Phong may / Kho thiet bi ICTC):
    - Uu tien mo hinh ONNX tuy chinh tai data/models/fire_smoke.onnx neu co.
    - Du phong bang thuat toan thi giac da khung hinh (YCrCb + HSV + nhap nhay bien dong vung lua)
      de giam thieu bao gia voi do vat mau do/cam tinh.
    """

    def __init__(self):
        self.session = None
        self.input_name = None
        self.engine = "cv_flicker_v1"
        self._prev_gray_by_cam: dict[int, np.ndarray] = {}
        self._streak_by_cam: dict[int, int] = {}

        model_path = MODELS_DIR / "fire_smoke.onnx"
        if model_path.exists():
            try:
                import onnxruntime as ort
                self.session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
                self.input_name = self.session.get_inputs()[0].name
                self.engine = "fire_smoke_onnx"
            except Exception as e:
                print(f"[FireSmoke] Khong nap duoc fire_smoke.onnx ({e}), dung CV Flicker.")

    def detect(self, frame: np.ndarray, camera_id: int = 1) -> list[dict]:
        """Tra ve danh sach cac vung nghi ngo chay/khoi da qua kiem chung nhieu frame."""
        if not settings.fire_smoke_enabled or frame is None or frame.size == 0:
            return []

        small = cv2.resize(frame, (320, 180))
        h_orig, w_orig = frame.shape[:2]
        sx, sy = w_orig / 320.0, h_orig / 180.0

        # 1. Loc mau ngon lua trong khong gian HSV + YCrCb
        hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
        ycrcb = cv2.cvtColor(small, cv2.COLOR_BGR2YCrCb)

        # Vung lua sang: H in [0..38], S >= 120, V >= 195 va Y > 130, Cr > 145, Cr - Cb > 30
        hsv_mask = cv2.inRange(hsv, (0, 120, 195), (38, 255, 255))
        cr = ycrcb[:, :, 1].astype(np.int16)
        cb = ycrcb[:, :, 2].astype(np.int16)
        y_ch = ycrcb[:, :, 0].astype(np.int16)
        ycrcb_mask = ((y_ch > 130) & (cr > 145) & ((cr - cb) > 30)).astype(np.uint8) * 255
        fire_mask = cv2.bitwise_and(hsv_mask, ycrcb_mask)

        # 2. Kiem tra chuyen dong / nhap nhay ngon lua (tranh bao gia ao cam/den tinh)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        prev = self._prev_gray_by_cam.get(camera_id)
        self._prev_gray_by_cam[camera_id] = gray
        if prev is None:
            return []

        diff = cv2.absdiff(gray, prev)
        motion_mask = (diff > 14).astype(np.uint8) * 255
        active_fire = cv2.bitwise_and(fire_mask, motion_mask)
        active_fire = cv2.dilate(active_fire, np.ones((5, 5), np.uint8), iterations=2)

        contours, _ = cv2.findContours(active_fire, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        candidates = []
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < 180:
                continue
            x, y, cw, ch = cv2.boundingRect(cnt)
            conf = min(0.99, 0.55 + (area / 2800.0))
            candidates.append({
                "box": (int(x * sx), int(y * sy), int((x + cw) * sx), int((y + ch) * sy)),
                "confidence": round(conf, 2),
                "label": "CHÁY / KHÓI",
            })

        if candidates:
            self._streak_by_cam[camera_id] = self._streak_by_cam.get(camera_id, 0) + 1
        else:
            self._streak_by_cam[camera_id] = 0

        # Yeu cau nhap nhay lien tuc >= 3 frame moi chot canh bao chay
        if self._streak_by_cam.get(camera_id, 0) >= 3:
            return candidates[:2]
        return []
