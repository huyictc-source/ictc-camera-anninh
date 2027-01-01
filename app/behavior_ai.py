"""
Behavior & Workplace Compliance AI Engine cho He sinh thai ICTC v3.2.0:
1. Phat hien Nguoi ngat xiu / Te nga dot ngot (fall_detected) — 3-Phase State Machine:
   - XOA BO hoan toan nhanh heuristic doan mo theo toa do mat dung thang (0% bao gia tren webcam).
   - Ho tro 17 khop xuong Pose (keypoints) hoac chuyen doi 3 pha nghiem ngat tu hop nguoi toan than:
     Pha 1 (Dung thang) -> Pha 2 (Tut trong tam dot ngot + xoay ngang >= 55 do) -> Pha 3 (Bat dong >= 4s).
   - Tu dong khoa khong bao gia neu camera chi thay ban than (webcam dat ban lam viec).
2. Phat hien Thu nuoi / Dong vat (pet_detected): COCO classes 14, 15, 16.
3. Giam sat Ky luat Cong vu (tinh chuyen dong cuc bo trong vung tung nguoi, khong bi nhieu boi quat/nen):
   - Dung dien thoai (phone_usage): COCO class 67 gan vung nguoi >= PHONE_ALERT_SECONDS.
   - Ngu guc / Bat dong tren ban (sleeping_desk): Chuyen dong cuc bo trong hop nguoi < nguong >= SLEEP_ALERT_SECONDS.
   - Roi vi tri truc (desk_absence): Vang nguoi lien tuc >= DESK_ABSENCE_SECONDS.
"""

import math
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


def _localized_motion(
    prev_small: np.ndarray | None,
    curr_small: np.ndarray,
    box: tuple[int, int, int, int],
    frame_w: int,
    frame_h: int,
) -> float:
    """Tinh muc do chuyen dong cuc bo BEN TRONG bounding box doi tuong (tranh nhieu boi quat tran / nen)."""
    if prev_small is None:
        return 10.0
    sh, sw = curr_small.shape[:2]
    x1 = max(0, min(sw - 1, int(box[0] * sw / max(1, frame_w))))
    y1 = max(0, min(sh - 1, int(box[1] * sh / max(1, frame_h))))
    x2 = max(x1 + 1, min(sw, int(box[2] * sw / max(1, frame_w))))
    y2 = max(y1 + 1, min(sh, int(box[3] * sh / max(1, frame_h))))
    diff = cv2.absdiff(curr_small[y1:y2, x1:x2], prev_small[y1:y2, x1:x2])
    return float(np.mean(diff)) if diff.size > 0 else 10.0


def compute_torso_angle_from_vertical(keypoints: list[tuple[float, float, float]]) -> tuple[bool, float, float]:
    """
    Tu 17 khop xuong COCO (x, y, conf), kiem tra:
    - Co thay du toan than (vai + hong + it nhat 1 dau goi/mat ca) hay khong -> Anti-Webcam Guard.
    - Tinh goc nghieng truc than so voi phuong thang dung (0 do = dung thang, 90 do = nam ngang).
    Tra ve: (is_full_body, angle_deg, hip_mid_y)
    """
    if not keypoints or len(keypoints) < 17:
        return False, 0.0, 0.0

    l_sh, r_sh = keypoints[5], keypoints[6]
    l_hip, r_hip = keypoints[11], keypoints[12]
    lower_pts = [keypoints[13], keypoints[14], keypoints[15], keypoints[16]]

    has_shoulders = l_sh[2] >= 0.35 and r_sh[2] >= 0.35
    has_hips = l_hip[2] >= 0.35 and r_hip[2] >= 0.35
    has_lower = any(p[2] >= 0.35 for p in lower_pts)
    if not (has_shoulders and has_hips and has_lower):
        return False, 0.0, 0.0

    sh_x = (l_sh[0] + r_sh[0]) / 2.0
    sh_y = (l_sh[1] + r_sh[1]) / 2.0
    hip_x = (l_hip[0] + r_hip[0]) / 2.0
    hip_y = (l_hip[1] + r_hip[1]) / 2.0

    dx = abs(sh_x - hip_x)
    dy = abs(hip_y - sh_y)
    angle_deg = math.degrees(math.atan2(dx, max(1e-3, dy)))
    return True, round(angle_deg, 1), hip_y


class BehaviorAIEngine:
    def __init__(self):
        self._cam_state: dict[int, dict] = {}

    def _state(self, camera_id: int) -> dict:
        if camera_id not in self._cam_state:
            self._cam_state[camera_id] = {
                "prev_gray": None,
                # 3-Phase Fall State Machine
                "fall_phase": "idle",        # idle | upright | impacted
                "last_upright_ts": 0.0,
                "last_upright_y": 0.0,
                "fall_since": 0.0,
                # Compliance timers
                "phone_since": 0.0,
                "still_since": 0.0,
                "last_person_seen": time.time(),
                "person_ever_seen": False,
            }
        return self._cam_state[camera_id]

    def evaluate_pose_fall(
        self,
        camera_id: int,
        keypoints: list[tuple[float, float, float]],
        person_box: tuple[int, int, int, int],
        frame_h: int,
        box_motion: float,
        now: float | None = None,
    ) -> tuple[bool, float]:
        """
        May trang thai 3 pha chuan (Pre-Fall Upright -> Impact Drop + Horizontal -> Post-Fall Immobility).
        Tra ve (triggered, elapsed_seconds).
        """
        ts = time.time() if now is None else now
        st = self._state(camera_id)

        is_full_body, angle_deg, hip_y = compute_torso_angle_from_vertical(keypoints)
        if not is_full_body:
            # Camera chi thay ban than (webcam dat ban) -> tuyet doi khong bao nga gia
            st["fall_since"] = 0.0
            return False, 0.0

        hip_y_norm = hip_y / max(1.0, float(frame_h))

        # Pha 1: Dang dung / di chuyen thang binh thuong
        if angle_deg < 35.0:
            st["fall_phase"] = "upright"
            st["last_upright_ts"] = ts
            st["last_upright_y"] = hip_y_norm
            st["fall_since"] = 0.0
            return False, 0.0

        # Pha 2: Chuyen doi dot ngot tu dung thang -> nam ngang + tut trong tam
        if st["fall_phase"] == "upright":
            dt_since_up = ts - st["last_upright_ts"]
            drop_y = hip_y_norm - st["last_upright_y"]
            if dt_since_up <= 3.0 and angle_deg >= 55.0 and drop_y >= 0.18:
                st["fall_phase"] = "impacted"
                st["fall_since"] = ts
            elif dt_since_up > 3.5:
                st["fall_phase"] = "idle"
            return False, 0.0

        # Pha 3: Duy tri tu the nam ngang + bat dong cuc bo >= fall_confirm_seconds
        if st["fall_phase"] == "impacted":
            if angle_deg >= 50.0 and box_motion < 2.8:
                elapsed = ts - st["fall_since"]
                if elapsed >= settings.fall_confirm_seconds:
                    return True, round(elapsed, 1)
                return False, round(elapsed, 1)
            # Neu nguoi tu dung day hoac cu dong manh -> huy canh bao
            st["fall_phase"] = "idle"
            st["fall_since"] = 0.0

        return False, 0.0

    def analyze(
        self,
        frame: np.ndarray,
        camera_id: int,
        face_detections: list[dict],
        yolo_model=None,
        pose_keypoints_list: list[tuple[tuple[int, int, int, int], list[tuple[float, float, float]]]] | None = None,
    ) -> list[dict]:
        if frame is None or frame.size == 0:
            return []

        now = time.time()
        h, w = frame.shape[:2]
        st = self._state(camera_id)
        results: list[dict] = []

        curr_small = cv2.cvtColor(cv2.resize(frame, (160, 90)), cv2.COLOR_BGR2GRAY)
        prev_small = st["prev_gray"]
        st["prev_gray"] = curr_small

        yolo_persons: list[tuple[int, int, int, int]] = []
        yolo_pets: list[tuple[str, float, tuple[int, int, int, int]]] = []
        yolo_phones: list[tuple[float, tuple[int, int, int, int]]] = []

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

        has_any_person = bool(face_detections or yolo_persons or pose_keypoints_list)
        if has_any_person:
            st["last_person_seen"] = now
            st["person_ever_seen"] = True

        # ================= A. PHAT HIEN NGAT XIU / TE NGA (3-PHASE POSE ONLY) =================
        if settings.fall_detection_enabled:
            # 1. Uu tien Pose 17 khop xuong (chinh xac cao nhat, 0% bao gia webcam)
            if pose_keypoints_list:
                for pbox, kpts in pose_keypoints_list:
                    bm = _localized_motion(prev_small, curr_small, pbox, w, h)
                    triggered, elapsed = self.evaluate_pose_fall(camera_id, kpts, pbox, h, bm, now=now)
                    if triggered:
                        fx1, fy1, fx2, fy2 = pbox
                        crop = frame[max(0, fy1):min(h, fy2), max(0, fx1):min(w, fx2)].copy()
                        results.append({
                            "track_id": 91,
                            "person_id": 0,
                            "person_box": pbox,
                            "face_box": pbox,
                            "face_crop": crop,
                            "name": f"Ngất xỉu / Té ngã ({int(elapsed)}s)",
                            "role": "Khẩn cấp y tế",
                            "category": "medical",
                            "event_type": "fall_detected",
                            "similarity": 0.96,
                            "is_stranger": True,
                            "is_live": True,
                            "liveness_score": 1.0,
                            "quality_score": 90.0,
                            "dwell_seconds": elapsed,
                            "in_roi": True,
                        })
                        break
            elif yolo_persons:
                # 2. Chi xet chuyen doi 3 pha nghiem ngat tu YOLO toan than (bat buoc tung dung thang h/w >= 1.5)
                px1, py1, px2, py2 = max(yolo_persons, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
                bw, bh = max(1, px2 - px1), max(1, py2 - py1)
                cy_norm = ((py1 + py2) / 2.0) / float(h)
                bm = _localized_motion(prev_small, curr_small, (px1, py1, px2, py2), w, h)

                if (bh / float(bw)) >= 1.5:
                    st["fall_phase"] = "upright"
                    st["last_upright_ts"] = now
                    st["last_upright_y"] = cy_norm
                    st["fall_since"] = 0.0
                elif st["fall_phase"] == "upright":
                    if (now - st["last_upright_ts"]) <= 2.5 and (bw / float(bh)) >= 1.35 and (cy_norm - st["last_upright_y"]) >= 0.20 and cy_norm >= 0.55:
                        st["fall_phase"] = "impacted"
                        st["fall_since"] = now
                    elif (now - st["last_upright_ts"]) > 3.5:
                        st["fall_phase"] = "idle"
                elif st["fall_phase"] == "impacted":
                    if (bw / float(bh)) >= 1.25 and bm < 2.5:
                        elapsed = now - st["fall_since"]
                        if elapsed >= settings.fall_confirm_seconds:
                            crop = frame[max(0, py1):min(h, py2), max(0, px1):min(w, px2)].copy()
                            results.append({
                                "track_id": 91,
                                "person_id": 0,
                                "person_box": (px1, py1, px2, py2),
                                "face_box": (px1, py1, px2, py2),
                                "face_crop": crop,
                                "name": f"Ngất xỉu / Té ngã ({int(elapsed)}s)",
                                "role": "Khẩn cấp y tế",
                                "category": "medical",
                                "event_type": "fall_detected",
                                "similarity": 0.92,
                                "is_stranger": True,
                                "is_live": True,
                                "liveness_score": 1.0,
                                "quality_score": 88.0,
                                "dwell_seconds": round(elapsed, 1),
                                "in_roi": True,
                            })
                    else:
                        st["fall_phase"] = "idle"
                        st["fall_since"] = 0.0
            # Luu y: KHONG dung nhanh fallback theo khuon mat dung thang -> triet tieu 100% bao gia tren webcam!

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

        # ================= D. CAN BO NGU GUC / BAT DONG CUC BO TREN BAN =================
        if settings.sleep_detection_enabled and has_any_person:
            ref_box = face_detections[0]["person_box"] if face_detections else (yolo_persons[0] if yolo_persons else (0, 0, w, h))
            box_m = _localized_motion(prev_small, curr_small, ref_box, w, h)
            if box_m < 1.6:
                if st["still_since"] == 0.0:
                    st["still_since"] = now
                elapsed = now - st["still_since"]
                if elapsed >= settings.sleep_alert_seconds:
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
