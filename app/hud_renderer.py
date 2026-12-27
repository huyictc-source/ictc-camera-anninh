import os
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont


def _load_vn_font(size: int = 16, bold: bool = True):
    candidates = [
        r"C:\Windows\Fonts\segoeuib.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arialbd.ttf" if bold else r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


FONT_SM = _load_vn_font(12, bold=True)
FONT_MD = _load_vn_font(14, bold=True)


def draw_corner_brackets(frame: np.ndarray, box: tuple[int, int, int, int], color: tuple[int, int, int], thickness: int = 2, length: int = 22):
    x1, y1, x2, y2 = box
    cv2.line(frame, (x1, y1), (x1 + length, y1), color, thickness)
    cv2.line(frame, (x1, y1), (x1, y1 + length), color, thickness)
    cv2.line(frame, (x2, y1), (x2 - length, y1), color, thickness)
    cv2.line(frame, (x2, y1), (x2, y1 + length), color, thickness)
    cv2.line(frame, (x1, y2), (x1 + length, y2), color, thickness)
    cv2.line(frame, (x1, y2), (x1, y2 - length), color, thickness)
    cv2.line(frame, (x2, y2), (x2 - length, y2), color, thickness)
    cv2.line(frame, (x2, y2), (x2, y2 - length), color, thickness)


def _color_for_event(event_type: str, category: str) -> tuple[tuple[int, int, int], tuple[int, int, int, int]]:
    if event_type == "fall_detected":
        return (120, 20, 255), (255, 20, 120, 245)     # Emergency Crimson-Pink
    if event_type == "pet_detected":
        return (190, 210, 20), (20, 210, 190, 235)     # Teal
    if event_type in ("phone_usage", "sleeping_desk", "desk_absence"):
        return (20, 180, 250), (250, 180, 20, 235)     # Gold / Amber Compliance
    if event_type == "fire_smoke":
        return (18, 92, 255), (255, 92, 18, 245)       # Flame Orange-Red
    if event_type == "loitering":
        return (168, 40, 225), (225, 40, 168, 245)     # Crimson Magenta
    if event_type == "person_no_face":
        return (22, 115, 249), (249, 115, 22, 235)     # Vivid Orange
    if event_type == "spoofing":
        return (11, 158, 245), (245, 158, 11, 235)     # Amber
    if event_type == "blacklist":
        return (38, 38, 220), (220, 38, 38, 245)       # Deep Red
    if event_type == "stranger":
        return (68, 68, 239), (239, 68, 68, 235)       # Alert Red
    if category == "vip":
        return (248, 189, 56), (56, 189, 248, 235)     # Cyan
    return (94, 197, 34), (34, 197, 94, 235)           # Emerald


def render_tactical_hud(
    frame: np.ndarray,
    detections: list[dict],
    camera_name: str,
    roi_polygon: list[list[float]] | None = None,
    snoozed: bool = False,
) -> np.ndarray:
    out = frame.copy()
    h, w = out.shape[:2]

    # 0. Ve Vung Cam ROI neu co
    if roi_polygon and len(roi_polygon) >= 3:
        pts = np.array([[int(p[0] * w), int(p[1] * h)] for p in roi_polygon], dtype=np.int32)
        overlay = out.copy()
        cv2.fillPoly(overlay, [pts], (68, 68, 239))
        cv2.addWeighted(overlay, 0.16, out, 0.84, 0, out)
        cv2.polylines(out, [pts], True, (68, 68, 239), 2, cv2.LINE_AA)
        for pt in pts:
            cv2.circle(out, (int(pt[0]), int(pt[1])), 4, (248, 189, 56), -1)

    has_fall = any(d.get("event_type") == "fall_detected" for d in detections)
    has_fire = any(d.get("event_type") == "fire_smoke" for d in detections)
    has_loiter = any(d.get("event_type") == "loitering" for d in detections)
    has_spoof = any(d.get("event_type") == "spoofing" for d in detections)
    has_compliance = any(d.get("event_type") in ("phone_usage", "sleeping_desk", "desk_absence") for d in detections)
    has_alert = any(d["is_stranger"] and d.get("in_roi", True) for d in detections)

    pip_target = None
    for det in detections:
        x1, y1, x2, y2 = det["person_box"]
        ev_type = det.get("event_type", "stranger" if det["is_stranger"] else "known")
        bgr_color, _ = _color_for_event(ev_type, det.get("category", "staff"))
        if not det.get("in_roi", True):
            bgr_color = (148, 163, 184)
        draw_corner_brackets(out, (x1, y1, x2, y2), bgr_color, thickness=3, length=24)
        cv2.rectangle(out, (x1, y1), (x2, y2), bgr_color, 1)

        if det["is_stranger"] and pip_target is None and det.get("face_crop") is not None:
            pip_target = det

    if pip_target is None and detections and detections[0].get("face_crop") is not None:
        pip_target = detections[0]

    pip_rect = None
    if pip_target is not None and pip_target["face_crop"].size > 0:
        pip_size = min(156, int(w * 0.21))
        px1 = w - pip_size - 18
        py1 = 48
        px2 = px1 + pip_size
        py2 = py1 + pip_size
        pip_rect = (px1, py1, px2, py2, pip_target)

        resized_face = cv2.resize(pip_target["face_crop"], (pip_size, pip_size))
        out[py1:py2, px1:px2] = resized_face
        ev_type = pip_target.get("event_type", "stranger" if pip_target["is_stranger"] else "known")
        pip_bgr, _ = _color_for_event(ev_type, pip_target.get("category", "staff"))
        cv2.rectangle(out, (px1, py1), (px2, py2), pip_bgr, 2)

        fx1, fy1, fx2, fy2 = pip_target["face_box"]
        face_anchor = (fx2, (fy1 + fy2) // 2)
        pip_anchor = (px1, (py1 + py2) // 2)
        cv2.line(out, face_anchor, pip_anchor, pip_bgr, 2, cv2.LINE_AA)
        cv2.circle(out, face_anchor, 4, pip_bgr, -1)

    rgb = cv2.cvtColor(out, cv2.COLOR_BGR2RGB)
    pil_img = Image.fromarray(rgb)
    draw = ImageDraw.Draw(pil_img, "RGBA")

    # 1. Badge trang thai goc trai tren
    if has_fall:
        badge_text = f"CẢNH BÁO Y TẾ KHẨN: NGẤT XỈU / TÉ NGÃ | {camera_name.upper()}"
        badge_bg, badge_border, text_color = (55, 10, 30, 240), (255, 20, 120, 255), (255, 228, 240, 255)
    elif has_fire:
        badge_text = f"CẢNH BÁO KHẨN: CHÁY / KHÓI | {camera_name.upper()}"
        badge_bg, badge_border, text_color = (50, 16, 8, 235), (255, 92, 18, 255), (255, 237, 213, 255)
    elif snoozed:
        badge_text = f"TẠM NGƯNG CẢNH BÁO | {camera_name.upper()}"
        badge_bg, badge_border, text_color = (30, 41, 59, 220), (245, 158, 11, 255), (254, 243, 199, 255)
    elif has_compliance:
        badge_text = f"GIÁM SÁT KỶ LUẬT CÔNG VỤ | {camera_name.upper()}"
        badge_bg, badge_border, text_color = (42, 30, 10, 225), (250, 180, 20, 255), (254, 243, 199, 255)
    elif has_loiter:
        badge_text = f"CẢNH BÁO LẢNG VẢNG | {camera_name.upper()}"
        badge_bg, badge_border, text_color = (42, 12, 36, 230), (225, 40, 168, 255), (253, 230, 248, 255)
    elif has_spoof:
        badge_text = f"CẢNH BÁO GIẢ MẠO (SPOOF) | {camera_name.upper()}"
        badge_bg, badge_border, text_color = (40, 24, 12, 225), (245, 158, 11, 255), (254, 243, 199, 255)
    elif has_alert:
        badge_text = f"CẢNH BÁO NGƯỜI LẠ | {camera_name.upper()}"
        badge_bg, badge_border, text_color = (35, 15, 20, 225), (239, 68, 68, 255), (254, 226, 226, 255)
    else:
        badge_text = f"GIÁM SÁT AN NINH AI | {camera_name.upper()}"
        badge_bg, badge_border, text_color = (15, 23, 42, 210), (56, 189, 248, 220), (224, 242, 254, 255)

    tb = draw.textbbox((0, 0), badge_text, font=FONT_MD)
    bw = (tb[2] - tb[0]) + 24
    bh = (tb[3] - tb[1]) + 12
    draw.rounded_rectangle([14, 12, 14 + bw, 12 + bh], radius=6, fill=badge_bg, outline=badge_border, width=2)
    draw.text((26, 17), badge_text, font=FONT_MD, fill=text_color)

    # 2. Nhan tung doi tuong
    for det in detections:
        x1, y1, x2, y2 = det["person_box"]
        track_id = det["track_id"]
        sim_pct = int(round(det["similarity"] * 100))
        dwell = int(det.get("dwell_seconds", 0))
        dwell_tag = f" · {dwell}s" if dwell >= 3 else ""
        ev_type = det.get("event_type", "stranger" if det["is_stranger"] else "known")
        _, rgba_bg = _color_for_event(ev_type, det.get("category", "staff"))

        if not det.get("in_roi", True):
            label = f"ID #{track_id:02d} | NGOÀI VÙNG CẤM"
            rgba_bg = (71, 85, 105, 210)
        elif ev_type == "fall_detected":
            label = f"KHẨN CẤP: {det['name'].upper()}"
        elif ev_type == "pet_detected":
            label = f"{det['name'].upper()} ({sim_pct}%)"
        elif ev_type in ("phone_usage", "sleeping_desk", "desk_absence"):
            label = f"KỶ LUẬT | {det['name'].upper()}"
        elif ev_type == "fire_smoke":
            label = f"CẢNH BÁO CHÁY / KHÓI ({sim_pct}%)"
        elif ev_type == "loitering":
            label = f"ID #{track_id:02d} | LẢNG VẢNG ({dwell}s)!"
        elif ev_type == "person_no_face":
            label = f"ID #{track_id:02d} | NGƯỜI CHƯA LỘ MẶT{dwell_tag}"
        elif ev_type == "spoofing":
            label = f"ID #{track_id:02d} | GIẢ MẠO (ẢNH/MÀN HÌNH)!"
        elif ev_type == "blacklist":
            label = f"ID #{track_id:02d} | BLACKLIST: {det['name'].upper()}"
        elif ev_type == "stranger":
            label = f"ID #{track_id:02d} | CẢNH BÁO: NGƯỜI LẠ!{dwell_tag}"
        elif det.get("category") == "vip":
            label = f"ID #{track_id:02d} | VIP: {det['name'].upper()} ({sim_pct}%)"
        else:
            label = f"ID #{track_id:02d} | {det['name'].upper()} ({sim_pct}%)"

        lb = draw.textbbox((0, 0), label, font=FONT_MD)
        lw = (lb[2] - lb[0]) + 16
        lh = (lb[3] - lb[1]) + 8
        ly = max(8, y1 - lh - 4)
        draw.rounded_rectangle([x1, ly, x1 + lw, ly + lh], radius=4, fill=rgba_bg)
        draw.text((x1 + 8, ly + 3), label, font=FONT_MD, fill=(255, 255, 255, 255))

    # 3. Header & Footer o PIP
    if pip_rect is not None:
        px1, py1, px2, py2, target = pip_rect
        live_pct = int(round(target.get("liveness_score", 1.0) * 100))
        q_pct = int(round(target.get("quality_score", 80.0)))
        header_txt = f"LIVE {live_pct}% · NÉT {q_pct}%"
        draw.rectangle([px1, py1 - 24, px2, py1], fill=(15, 23, 42, 235))
        hb = draw.textbbox((0, 0), header_txt, font=FONT_SM)
        hx = px1 + max(4, (px2 - px1 - (hb[2] - hb[0])) // 2)
        draw.text((hx, py1 - 20), header_txt, font=FONT_SM, fill=(226, 232, 240, 255))

        sim_pct = int(round(target["similarity"] * 100))
        ev_type = target.get("event_type", "stranger" if target["is_stranger"] else "known")
        _, foot_bg = _color_for_event(ev_type, target.get("category", "staff"))
        foot_map = {
            "fire_smoke": "CHÁY / KHÓI SỚM",
            "loitering": f"LẢNG VẢNG ({int(target.get('dwell_seconds', 0))}s)",
            "person_no_face": "CHƯA LỘ MẶT",
            "spoofing": "GIẢ MẠO (SPOOF)",
            "blacklist": f"BLACKLIST ({sim_pct}%)",
            "stranger": f"NGƯỜI LẠ ({sim_pct}%)",
        }
        foot_txt = foot_map.get(ev_type, f"{target['name']} ({sim_pct}%)")

        draw.rectangle([px1, py2, px2, py2 + 26], fill=foot_bg)
        fb = draw.textbbox((0, 0), foot_txt, font=FONT_SM)
        fx = px1 + max(4, (px2 - px1 - (fb[2] - fb[0])) // 2)
        draw.text((fx, py2 + 5), foot_txt, font=FONT_SM, fill=(255, 255, 255, 255))

    return cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
