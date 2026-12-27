"""
Behavior & Workplace Compliance AI Engine cho He sinh thai ICTC v3.1.0:
1. Phat hien Nguoi ngat xiu / Te nga dot ngot (fall_detected):
   - Ket hop ty le khung hinh nam ngang (w/h >= 1.25), do tut cao dot ngot (vertical drop)
     va kiem chung duy tri trang thai nam/bat dong >= FALL_CONFIRM_SECONDS.
2. Phat hien Thu nuoi / Dong vat (pet_detected):
   - Phat hien Cho / Meo / Chim (COCO classes 14, 15, 16) bang YOLO / OpenCV DNN ONNX.
3. Giam sat Ky luat Cong vu / Can bo lam viec rieng:
   - Dung dien thoai (phone_usage): COCO class 67 (cell phone) gan vung nguoi >= PHONE_ALERT_SECONDS.
   - Ngu guc / Bat dong tren ban (sleeping_desk): Dau/nguoi bat dong hoan toan lau >= SLEEP_ALERT_SECONDS.
   - Roi vi tri truc (desk_absence): Vung giam sat ban truc vang nguoi lien tuc >= DESK_ABSENCE_SECONDS.
"""

import time
import cv2
import numpy as np
from app.config import settings

COCO_PET_LABELS = {14: "Chim", 15: "Mèo", 16: "Chó"}
COCO_PHONE_CLASS = 67


def _boxes_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int], margin: int = 35) -> bool:
    return not (
        a[2] + margin < b[0]
        or a[0] - margin > b[2]
        or a[3] + margin < b[1]
        or a[1] - margin > b[3]
    )


class BehaviorAIEngine:
    def __init__(self):
        # camera_id -> state dict
        self._cam_state: dict[int, dict] = {}

    def _state(self, camera_id: int) -> dict:
        if camera_id not in self._cam_state:
            self._cam_state[camera_id] = {
                "prev_gray": None,
                "fall_since": 0.0,
                "phone_since": 0.0,
                "still_since": 0.0,
                "last_person_seen": time.time(),
                "person_ever_seen": False,
                "prev_face_y": None,
            }
        return self._cam_state[camera_id]

    def analyze(
        self,
        frame: np.ndarray,
        camera_id: int,
        face_detections: list[dict],
        yolo_model=None,
    ) -> list[dict]:
        """
        Tra ve danh sach cac su kien hanh vi bo sung (cung dinh dang detection voi SecurityVisionEngine):
        - fall_detected
        - pet_detected
        - phone_usage
        - sleeping_desk
        - desk_absence
        """
        if frame is None or frame.size == 0:
            return []

        now = time.time()
        h, w = frame.shape[:2]
        st = self._state(camera_id)
        results: list[dict] = []

        # Tinh muc do chuyen dong tong the cua khung hinh (phuc vu fall immobility & sleeping)
        small_gray = cv2.cvtColor(cv2.resize(frame, (160, 90)), cv2.COLOR_BGR2GRAY)
        motion_level = 10.0
        if st["prev_gray"] is not None:
            motion_level = float(np.mean(cv2.absdiff(small_gray, st["prev_gray"])))
        st["prev_gray"] = small_gray

        yolo_persons: list[tuple[int, int, int, int]] = []
        yolo_pets: list[tuple[str, float, tuple[int, int, int, int]]] = []
        yolo_phones: list[tuple[float, tuple[int, int, int, int]]] = []

        # 1. Neu co YOLO, quet 1 luot duy nhat cho person(0), pets(14,15,16), cell phone(67)
        need_yolo = settings.fall_detection_enabled or settings.pet_detection_enabled or settings.phone_usage_enabled
        if yolo_model is not None and need_yolo:
            try:
                preds = yolo_model.predict(frame, classes=[0, 14, 15, 16, 67], conf=0.45, verbose=False)
                for r in preds:
                    for b in r.boxes:
                        cls_id = int(b.cls[0])
                        conf = float(b.conf[0])
                        x1, y1, x2, y2 = [max(0, int(v)) for v in b.xyxy[0].tolist()]
                        x2, y2 = min(w, x2), min(h, y2)
                        if cls_id == 0 and (x2 - x1) >= 35 and (y2 - y1) >= 35:
                            yolo_persons.append((x1, y1, x2, y2))
                        elif cls_id in COCO_PET_LABELS and conf >= 0.55:
                            yolo_pets.append((COCO_PET_LABELS[cls_id], conf, (x1, y1, x2, y2)))
                        elif cls_id == COCO_PHONE_CLASS and conf >= 0.45:
                            yolo_phones.append((conf, (x1, y1, x2, y2)))
            except Exception:
                pass

        has_any_person = bool(face_detections or yolo_persons)
        if has_any_person:
            st["last_person_seen"] = now
            st["person_ever_seen"] = True

        # ================= A. PHAT HIEN NGUOI NGAT XIU / TE NGA =================
        if settings.fall_detection_enabled:
            fall_box = None
            # Cach 1: Kiem tra ty le nam ngang (w/h >= 1.25) tu YOLO person box
            for (px1, py1, px2, py2) in yolo_persons:
                bw, bh = max(1, px2 - px1), max(1, py2 - py1)
                cy_norm = ((py1 + py2) / 2.0) / float(h)
                if (bw / float(bh)) >= 1.25 and cy_norm >= 0.45:
                    fall_box = (px1, py1, px2, py2)
                    break

            # Cach 2 (Fallback khi khong co YOLO): Phat hien dau/mat tut dot ngot xuong vung thap & bat dong
            if fall_box is None and face_detections:
                f0 = face_detections[0]["face_box"]
                fy_norm = ((f0[1] + f0[3]) / 2.0) / float(h)
                prev_fy = st["prev_face_y"]
                st["prev_face_y"] = fy_norm
                if prev_fy is not None and (fy_norm - prev_fy) > 0.22 and fy_norm > 0.68:
                    fall_box = face_detections[0]["person_box"]
                elif fy_norm > 0.78 and motion_level < 2.2:
                    fall_box = face_detections[0]["person_box"]

            if fall_box is not None:
                if st["fall_since"] == 0.0:
                    st["fall_since"] = now
                elapsed = now - st["fall_since"]
                if elapsed >= settings.fall_confirm_seconds:
                    fx1, fy1, fx2, fy2 = fall_box
                    crop = frame[max(0, fy1):min(h, fy2), max(0, fx1):min(w, fx2)].copy()
                    results.append({
                        "track_id": 91,
                        "person_id": 0,
                        "person_box": fall_box,
                        "face_box": fall_box,
                        "face_crop": crop,
                        "name": f"Ngất xỉu / Té ngã ({int(elapsed)}s)",
                        "role": "Khẩn cấp y tế",
                        "category": "medical",
                        "event_type": "fall_detected",
                        "similarity": 0.95,
                        "is_stranger": True,
                        "is_live": True,
                        "liveness_score": 1.0,
                        "quality_score": 88.0,
                        "dwell_seconds": round(elapsed, 1),
                        "in_roi": True,
                    })
            else:
                st["fall_since"] = 0.0

        # ================= B. PHAT HIEN THU NUOI / DONG VAT =================
        if settings.pet_detection_enabled and yolo_pets:
            for idx, (pet_label, conf, pbox) in enumerate(yolo_pets[:2]):
                px1, py1, px2, py2 = pbox
                crop = frame[max(0, py1):min(h, py2), max(0, px1):min(w, px2)].copy()
                results.append({
                    "track_id": 80 + idx,
                    "person_id": 0,
                    "person_box": pbox,
                    "face_box": pbox,
                    "face_crop": crop,
                    "name": f"Thú nuôi ({pet_label})",
                    "role": "Động vật",
                    "category": "pet",
                    "event_type": "pet_detected",
                    "similarity": conf,
                    "is_stranger": True,
                    "is_live": True,
                    "liveness_score": 1.0,
                    "quality_score": 85.0,
                    "dwell_seconds": 0.0,
                    "in_roi": True,
                })

        # ================= C. CAN BO DUNG DIEN THOAI TRONG GIO LAM =================
        if settings.phone_usage_enabled:
            phone_hit = None
            person_boxes = yolo_persons or [d["person_box"] for d in face_detections]
            for conf, ph_box in yolo_phones:
                if not person_boxes or any(_boxes_overlap(ph_box, pb, margin=50) for pb in person_boxes):
                    phone_hit = (conf, ph_box)
                    break

            if phone_hit is not None:
                if st["phone_since"] == 0.0:
                    st["phone_since"] = now
                elapsed = now - st["phone_since"]
                if elapsed >= settings.phone_alert_seconds:
                    conf, ph_box = phone_hit
                    px1, py1, px2, py2 = ph_box
                    crop = frame[max(0, py1):min(h, py2), max(0, px1):min(w, px2)].copy()
                    staff_name = face_detections[0]["name"] if face_detections else "Cán bộ"
                    results.append({
                        "track_id": 71,
                        "person_id": 0,
                        "person_box": ph_box,
                        "face_box": ph_box,
                        "face_crop": crop,
                        "name": f"{staff_name} — Dùng điện thoại ({int(elapsed)}s)",
                        "role": "Kỷ luật công vụ",
                        "category": "compliance",
                        "event_type": "phone_usage",
                        "similarity": conf,
                        "is_stranger": True,
                        "is_live": True,
                        "liveness_score": 1.0,
                        "quality_score": 85.0,
                        "dwell_seconds": round(elapsed, 1),
                        "in_roi": True,
                    })
            else:
                st["phone_since"] = 0.0

        # ================= D. CAN BO NGU GUC / BAT DONG TREN BAN =================
        if settings.sleep_detection_enabled and has_any_person:
            if motion_level < 1.6:
                if st["still_since"] == 0.0:
                    st["still_since"] = now
                elapsed = now - st["still_since"]
                if elapsed >= settings.sleep_alert_seconds:
                    ref_box = face_detections[0]["person_box"] if face_detections else yolo_persons[0]
                    rx1, ry1, rx2, ry2 = ref_box
                    crop = frame[max(0, ry1):min(h, ry2), max(0, rx1):min(w, rx2)].copy()
                    staff_name = face_detections[0]["name"] if face_detections else "Cán bộ"
                    results.append({
                        "track_id": 72,
                        "person_id": 0,
                        "person_box": ref_box,
                        "face_box": ref_box,
                        "face_crop": crop,
                        "name": f"{staff_name} — Nghi ngủ gục / Bất động ({int(elapsed)}s)",
                        "role": "Kỷ luật công vụ",
                        "category": "compliance",
                        "event_type": "sleeping_desk",
                        "similarity": 0.9,
                        "is_stranger": True,
                        "is_live": True,
                        "liveness_score": 1.0,
                        "quality_score": 80.0,
                        "dwell_seconds": round(elapsed, 1),
                        "in_roi": True,
                    })
            else:
                st["still_since"] = 0.0
        else:
            st["still_since"] = 0.0

        # ================= E. ROI VI TRI TRUC / VANG MAT TAI BAN =================
        if settings.desk_absence_enabled and st["person_ever_seen"] and not has_any_person:
            absent_sec = now - st["last_person_seen"]
            if absent_sec >= settings.desk_absence_seconds:
                box = (int(w * 0.2), int(h * 0.2), int(w * 0.8), int(h * 0.8))
                results.append({
                    "track_id": 73,
                    "person_id": 0,
                    "person_box": box,
                    "face_box": box,
                    "face_crop": frame.copy(),
                    "name": f"Rời vị trí trực ({int(absent_sec)}s)",
                    "role": "Kỷ luật công vụ",
                    "category": "compliance",
                    "event_type": "desk_absence",
                    "similarity": 1.0,
                    "is_stranger": True,
                    "is_live": True,
                    "liveness_score": 1.0,
                    "quality_score": 80.0,
                    "dwell_seconds": round(absent_sec, 1),
                    "in_roi": True,
                })

        return results
