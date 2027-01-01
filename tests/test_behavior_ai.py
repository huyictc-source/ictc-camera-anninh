import time
import numpy as np
from app.behavior_ai import BehaviorAIEngine
from app.config import settings


def _make_keypoints(sh_xy, hip_xy, knee_xy=None, ankle_xy=None):
    kpts = [(0.0, 0.0, 0.0)] * 17
    kpts[5] = (sh_xy[0] - 20, sh_xy[1], 0.9)
    kpts[6] = (sh_xy[0] + 20, sh_xy[1], 0.9)
    kpts[11] = (hip_xy[0] - 18, hip_xy[1], 0.9)
    kpts[12] = (hip_xy[0] + 18, hip_xy[1], 0.9)
    if knee_xy:
        kpts[13] = (knee_xy[0] - 15, knee_xy[1], 0.9)
        kpts[14] = (knee_xy[0] + 15, knee_xy[1], 0.9)
    if ankle_xy:
        kpts[15] = (ankle_xy[0] - 15, ankle_xy[1], 0.9)
        kpts[16] = (ankle_xy[0] + 15, ankle_xy[1], 0.9)
    return kpts


def test_standing_person_on_webcam_zero_false_fall():
    """Hoi quy loi thuc te: dung/ngoi yen truoc webcam voi mat o vung thap TUYET DOI KHONG bao ngat xiu."""
    beh = BehaviorAIEngine()
    settings.fall_detection_enabled = True
    settings.fall_confirm_seconds = 0.05
    frame = np.full((480, 640, 3), 95, dtype=np.uint8)
    face_low = [{"person_box": (120, 320, 420, 470), "face_box": (220, 360, 320, 450), "name": "Người lạ"}]

    for _ in range(6):
        res = beh.analyze(frame, camera_id=101, face_detections=face_low)
        assert not any(d["event_type"] == "fall_detected" for d in res)
        time.sleep(0.03)


def test_upper_body_pose_webcam_zero_false_fall():
    """Anti-Webcam Guard: chi thay vai + hong (khong thay dau goi/mat ca) -> 0 bao nga gia."""
    beh = BehaviorAIEngine()
    settings.fall_detection_enabled = True
    settings.fall_confirm_seconds = 0.05
    # Horizontal-ish upper body without lower body keypoints
    kpts_upper = _make_keypoints(sh_xy=(200, 380), hip_xy=(340, 390), knee_xy=None, ankle_xy=None)
    t0 = 1000.0
    trig1, _ = beh.evaluate_pose_fall(102, kpts_upper, (150, 320, 380, 440), 480, box_motion=0.2, now=t0)
    trig2, _ = beh.evaluate_pose_fall(102, kpts_upper, (150, 320, 380, 440), 480, box_motion=0.2, now=t0 + 5.0)
    assert not trig1 and not trig2


def test_true_3phase_pose_fall_triggers_alert():
    """Kich ban te nga 3 pha thuc su: Dung thang -> Tut trong tam + Nam ngang -> Bat dong >= fall_confirm_seconds."""
    beh = BehaviorAIEngine()
    settings.fall_detection_enabled = True
    settings.fall_confirm_seconds = 4.0

    # Pha 1: Dung thang (hip_y = 220/480 = 0.46, goc ~ 0 do)
    kpts_up = _make_keypoints(sh_xy=(300, 120), hip_xy=(300, 220), knee_xy=(300, 330), ankle_xy=(300, 440))
    t0 = 2000.0
    trig, _ = beh.evaluate_pose_fall(103, kpts_up, (250, 100, 350, 450), 480, box_motion=3.0, now=t0)
    assert not trig

    # Pha 2: Nga xuong san (hip_y tut xuong 400/480 = 0.83, drop = 0.37 >= 0.18, goc ~ 84 do >= 55 do)
    kpts_down = _make_keypoints(sh_xy=(180, 385), hip_xy=(310, 400), knee_xy=(410, 405), ankle_xy=(500, 410))
    trig, _ = beh.evaluate_pose_fall(103, kpts_down, (150, 350, 520, 440), 480, box_motion=8.0, now=t0 + 1.0)
    assert not trig  # Chua du thoi gian bat dong

    # Pha 3: Bat dong sau 4.5 giay -> PHAI kich hoat fall_detected
    trig, elapsed = beh.evaluate_pose_fall(103, kpts_down, (150, 350, 520, 440), 480, box_motion=0.4, now=t0 + 5.5)
    assert trig and elapsed >= 4.0


def test_localized_sleeping_ignores_background_flicker():
    """Chuyen dong nen (quat tran/den) ben ngoai hop nguoi KHONG lam hong bo dem ngu guc."""
    beh = BehaviorAIEngine()
    settings.sleep_detection_enabled = True
    settings.sleep_alert_seconds = 0.05

    person_box = (50, 50, 200, 350)
    face = [{"person_box": person_box, "face_box": (90, 80, 150, 140), "name": "Cán bộ A"}]

    for i in range(4):
        frame = np.full((480, 640, 3), 100, dtype=np.uint8)
        # Lam nhay manh goc phai (ngoai hop nguoi)
        frame[:, 350:] = 250 if (i % 2 == 0) else 10
        res = beh.analyze(frame, camera_id=104, face_detections=face)
        if i >= 2:
            if any(d["event_type"] == "sleeping_desk" for d in res):
                return
        time.sleep(0.04)
    raise AssertionError("Localized sleeping_desk should trigger despite background flicker")
