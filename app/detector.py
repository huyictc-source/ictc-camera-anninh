import math
import time
import cv2
import numpy as np
from app.ai_modules import FireSmokeDetector, score_face_quality
from app.ai_pack import SFACE_FILE, YUNET_FILE, is_ai_pack_installed
from app.behavior_ai import BehaviorAIEngine
from app.config import MODELS_DIR, settings
from app.database import list_known_persons


def cosine_similarity(vec_a: np.ndarray, vec_b: np.ndarray) -> float:
    norm_a = np.linalg.norm(vec_a)
    norm_b = np.linalg.norm(vec_b)
    if norm_a == 0 or norm_b == 0:
        return 0.0
    sim = float(np.dot(vec_a, vec_b) / (norm_a * norm_b))
    return max(0.0, min(1.0, sim))


def point_in_roi(cx: float, cy: float, roi_polygon: list[list[float]] | None, w: int, h: int) -> bool:
    if not roi_polygon or len(roi_polygon) < 3:
        return True
    pts = np.array([[int(p[0] * w), int(p[1] * h)] for p in roi_polygon], dtype=np.int32)
    return cv2.pointPolygonTest(pts, (float(cx), float(cy)), False) >= 0


def _box_iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    if inter <= 0:
        return 0.0
    area_a = max(1, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / float(area_a + area_b - inter)


class LivenessDetector:
    """Chong gia mao khuon mat: MiniFASNetV2 ONNX hoac Heuristic Laplacian/YCrCb."""

    def __init__(self):
        self.session = None
        self.input_name = None
        self.engine = "heuristic_v2"
        model_path = MODELS_DIR / "minifasnet.onnx"
        if model_path.exists():
            try:
                import onnxruntime as ort
                self.session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
                self.input_name = self.session.get_inputs()[0].name
                self.engine = "minifasnet_onnx"
            except Exception as e:
                print(f"[Liveness] Khong nap duoc minifasnet.onnx ({e}), dung heuristic.")

    def check(self, face_bgr: np.ndarray) -> tuple[bool, float]:
        if not settings.liveness_enabled:
            return True, 1.0
        if face_bgr is None or face_bgr.size == 0 or face_bgr.shape[0] < 32 or face_bgr.shape[1] < 32:
            return True, 0.85

        if self.session is not None and self.input_name is not None:
            try:
                img = cv2.resize(face_bgr, (80, 80)).astype(np.float32)
                img = np.transpose(img, (2, 0, 1))[None, ...]
                logits = self.session.run(None, {self.input_name: img})[0][0]
                exp = np.exp(logits - np.max(logits))
                probs = exp / np.sum(exp)
                real_score = float(probs[1]) if len(probs) > 1 else float(probs[0])
                return real_score >= settings.liveness_threshold, round(real_score, 3)
            except Exception:
                pass

        resized = cv2.resize(face_bgr, (96, 96))
        gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
        lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        ycrcb = cv2.cvtColor(resized, cv2.COLOR_BGR2YCrCb)
        cr_std = float(np.std(ycrcb[:, :, 1]))
        cb_std = float(np.std(ycrcb[:, :, 2]))
        hsv = cv2.cvtColor(resized, cv2.COLOR_BGR2HSV)
        glare_ratio = float(np.mean((hsv[:, :, 2] > 245) & (hsv[:, :, 1] < 25)))

        sharp_score = min(1.0, lap_var / 90.0)
        color_score = min(1.0, (cr_std + cb_std) / 14.0)
        glare_penalty = min(0.55, glare_ratio * 2.2)
        score = max(0.05, min(0.99, 0.45 * sharp_score + 0.55 * color_score - glare_penalty))
        is_live = score >= (settings.liveness_threshold * 0.65)
        return is_live, round(score, 3)


class SecurityVisionEngine:
    """
    Loi AI Da Tang ICTC 2.5:
    - Tang 1: YOLO Person Detection (hoac HOG Fallback) -> bat ca nguoi quay lung / deo khau trang
    - Tang 2: Loc Vung Cam ROI + Tinh Dwell Time (Phat hien Lang vang / Loitering)
    - Tang 3: InsightFace ArcFace 512-D (Multi-embedding) + MiniFASNet Liveness + Best-Shot Quality
    - Tang 4: Fire & Smoke Early Detection (PCCC phong may / kho thiet bi)
    """

    def __init__(self):
        self.mode = "opencv_fallback"
        self.execution_provider = "CPU"
        self.face_app = None
        self.yunet = None
        self.sface = None
        self.face_cascade = None
        self.yolo_model = None
        self.hog_person = None
        self.liveness = LivenessDetector()
        self.fire_smoke = FireSmokeDetector()
        self.behavior = BehaviorAIEngine()
        self.known_faces = []
        # track_id -> (cx, cy, first_seen, last_seen)
        self._tracks_by_cam: dict[int, dict[int, tuple[int, int, float, float]]] = {}
        self._next_track_id = 1

        self._init_models()
        self.reload_known_faces()

    def _select_onnx_providers(self) -> list[str]:
        pref = settings.ai_provider
        try:
            import onnxruntime as ort
            avail = ort.get_available_providers()
        except Exception:
            return ["CPUExecutionProvider"]

        if pref == "cuda" and "CUDAExecutionProvider" in avail:
            self.execution_provider = "CUDA"
            return ["CUDAExecutionProvider", "CPUExecutionProvider"]
        if pref == "directml" and "DmlExecutionProvider" in avail:
            self.execution_provider = "DirectML"
            return ["DmlExecutionProvider", "CPUExecutionProvider"]
        if pref == "auto":
            if "CUDAExecutionProvider" in avail:
                self.execution_provider = "CUDA"
                return ["CUDAExecutionProvider", "CPUExecutionProvider"]
            if "DmlExecutionProvider" in avail:
                self.execution_provider = "DirectML"
                return ["DmlExecutionProvider", "CPUExecutionProvider"]
        self.execution_provider = "CPU"
        return ["CPUExecutionProvider"]

    def _init_models(self):
        self.face_cascade = None
        if hasattr(cv2, "CascadeClassifier") and hasattr(cv2, "data"):
            try:
                cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
                self.face_cascade = cv2.CascadeClassifier(cascade_path)
            except Exception:
                self.face_cascade = None

        try:
            self.hog_person = cv2.HOGDescriptor()
            self.hog_person.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
        except Exception:
            self.hog_person = None

        try:
            from insightface.app import FaceAnalysis
            providers = self._select_onnx_providers()
            self.face_app = FaceAnalysis(name="buffalo_l", providers=providers)
            self.face_app.prepare(ctx_id=0, det_size=(640, 640))
            self.mode = "insightface_arcface"
        except Exception as e:
            print(f"[VisionEngine] InsightFace chua san sang ({e}). Kiem tra goi AI YuNet+SFace...")
            self._init_yunet_sface()

        if settings.yolo_enabled:
            try:
                from ultralytics import YOLO
                self.yolo_model = YOLO("yolov8n.pt")
            except Exception:
                self.yolo_model = None

    def _init_yunet_sface(self):
        self.yunet = None
        self.sface = None
        if is_ai_pack_installed() and hasattr(cv2, "FaceDetectorYN") and hasattr(cv2, "FaceRecognizerSF"):
            try:
                self.yunet = cv2.FaceDetectorYN.create(str(YUNET_FILE), "", (320, 320), 0.72, 0.3, 5000)
                self.sface = cv2.FaceRecognizerSF.create(str(SFACE_FILE), "")
                self.mode = "opencv_yunet_sface"
                self.execution_provider = "OpenCV-DNN"
                return
            except Exception as e:
                print(f"[VisionEngine] Khong nap duoc YuNet+SFace ({e}).")
        self.mode = "opencv_fallback"
        self.execution_provider = "CPU"

    def reload_models(self):
        if self.mode != "insightface_arcface":
            self._init_yunet_sface()
        self.reload_known_faces()

    def reload_known_faces(self):
        records = list_known_persons(include_embeddings=True)
        loaded = []
        for r in records:
            embs = [np.array(e, dtype=np.float32) for e in r.get("embeddings", [r["embedding"]])]
            loaded.append({
                "id": r["id"],
                "name": r["name"],
                "role": r["role"],
                "category": r.get("category", "staff"),
                "embeddings": embs,
            })
        self.known_faces = loaded

    def _fallback_embedding(self, face_bgr: np.ndarray) -> np.ndarray:
        gray = cv2.cvtColor(cv2.resize(face_bgr, (64, 64)), cv2.COLOR_BGR2GRAY)
        gray = cv2.equalizeHist(gray)
        vec = gray.flatten().astype(np.float32)
        norm = np.linalg.norm(vec)
        return vec / norm if norm > 0 else vec

    def extract_single_embedding(self, image_bgr: np.ndarray) -> tuple[list[float] | None, np.ndarray | None]:
        if self.mode == "insightface_arcface" and self.face_app is not None:
            faces = self.face_app.get(image_bgr)
            if not faces:
                return None, None
            faces = sorted(faces, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]), reverse=True)
            f = faces[0]
            h, w = image_bgr.shape[:2]
            x1, y1, x2, y2 = [max(0, int(v)) for v in f.bbox]
            x2, y2 = min(w, x2), min(h, y2)
            crop = image_bgr[y1:y2, x1:x2].copy()
            return f.normed_embedding.tolist(), crop

        if self.mode == "opencv_yunet_sface" and self.yunet is not None and self.sface is not None:
            h, w = image_bgr.shape[:2]
            self.yunet.setInputSize((w, h))
            _, faces = self.yunet.detect(image_bgr)
            if faces is None or len(faces) == 0:
                return None, None
            best = max(faces, key=lambda f: f[2] * f[3])
            aligned = self.sface.alignCrop(image_bgr, best)
            feat = self.sface.feature(aligned).flatten().astype(np.float32)
            norm = np.linalg.norm(feat)
            if norm > 0:
                feat = feat / norm
            x, y, fw, fh = [max(0, int(v)) for v in best[:4]]
            crop = image_bgr[y : min(h, y + fh), x : min(w, x + fw)].copy()
            return feat.tolist(), crop

        if self.face_cascade is None:
            return None, None
        gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
        rects = self.face_cascade.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(48, 48))
        if len(rects) == 0:
            return None, None
        x, y, w, h = sorted(rects, key=lambda r: r[2] * r[3], reverse=True)[0]
        crop = image_bgr[y : y + h, x : x + w].copy()
        emb = self._fallback_embedding(crop)
        return emb.tolist(), crop

    def _assign_track(self, camera_id: int, box: tuple[int, int, int, int]) -> tuple[int, float]:
        """Tra ve (track_id, dwell_seconds)."""
        cx = (box[0] + box[2]) // 2
        cy = (box[1] + box[3]) // 2
        now = time.time()
        tracks = self._tracks_by_cam.setdefault(camera_id, {})

        expired = [tid for tid, (_, _, _, last_ts) in tracks.items() if now - last_ts > 4.5]
        for tid in expired:
            del tracks[tid]

        best_id = None
        best_dist = 150.0
        for tid, (tx, ty, _, _) in tracks.items():
            dist = math.hypot(cx - tx, cy - ty)
            if dist < best_dist:
                best_dist = dist
                best_id = tid

        if best_id is None:
            best_id = self._next_track_id
            self._next_track_id += 1
            first_seen = now
        else:
            first_seen = tracks[best_id][2]

        tracks[best_id] = (cx, cy, first_seen, now)
        return best_id, round(now - first_seen, 1)

    def _match_identity(self, emb: np.ndarray) -> tuple[int, str, str, str, float, bool]:
        if not self.known_faces:
            return 0, "Người lạ", "Khách lạ", "stranger", 0.0, True

        best_pid = 0
        best_name = "Người lạ"
        best_role = "Khách lạ"
        best_cat = "stranger"
        best_sim = 0.0
        for person in self.known_faces:
            for ref in person["embeddings"]:
                if ref.shape != emb.shape:
                    continue
                sim = cosine_similarity(emb, ref)
                if sim > best_sim:
                    best_sim = sim
                    best_pid = person["id"]
                    best_name = person["name"]
                    best_role = person.get("role", "Nhân sự")
                    best_cat = person["category"]

        if self.mode == "insightface_arcface":
            threshold = settings.face_match_threshold
        elif self.mode == "opencv_yunet_sface":
            threshold = max(0.36, settings.face_match_threshold - 0.06)
        else:
            threshold = 0.82
        if best_sim >= threshold:
            is_alert = best_cat == "blacklist"
            return best_pid, best_name, best_role, best_cat, best_sim, is_alert
        return 0, "Người lạ", "Khách lạ", "stranger", 0.0 if best_sim < threshold * 0.65 else best_sim, True

    def _detect_persons(self, frame: np.ndarray) -> list[tuple[int, int, int, int]]:
        """Tang 1: Phat hien toan than nguoi bang YOLO (neu co)."""
        if not settings.person_no_face_enabled:
            return []
        if self.yolo_model is not None:
            try:
                results = self.yolo_model.predict(frame, classes=[0], conf=0.45, verbose=False)
                boxes = []
                for r in results:
                    for b in r.boxes:
                        x1, y1, x2, y2 = [int(v) for v in b.xyxy[0].tolist()]
                        if (x2 - x1) >= 40 and (y2 - y1) >= 70:
                            boxes.append((x1, y1, x2, y2))
                return boxes
            except Exception:
                return []
        return []

    def _build_detection(
        self,
        frame: np.ndarray,
        camera_id: int,
        face_box: tuple[int, int, int, int],
        person_box: tuple[int, int, int, int],
        emb: np.ndarray,
        roi_polygon: list[list[float]] | None,
    ) -> dict:
        h, w = frame.shape[:2]
        fx1, fy1, fx2, fy2 = face_box
        px1, py1, px2, py2 = person_box
        fw = max(1, fx2 - fx1)
        pad = int(fw * 0.22)
        cx1, cy1 = max(0, fx1 - pad), max(0, fy1 - pad)
        cx2, cy2 = min(w, fx2 + pad), min(h, fy2 + pad)
        face_crop = frame[cy1:cy2, cx1:cx2].copy()

        person_id, name, role, category, sim, is_stranger = self._match_identity(emb)
        is_live, liveness_score = self.liveness.check(face_crop)
        quality_score = score_face_quality(face_crop)
        in_roi = point_in_roi((px1 + px2) / 2.0, (py1 + py2) / 2.0, roi_polygon, w, h)
        track_id, dwell_seconds = self._assign_track(camera_id, person_box)

        if not is_live:
            event_type = "spoofing"
            is_alert = True
        elif category == "blacklist":
            event_type = "blacklist"
            is_alert = True
        elif is_stranger:
            if settings.loitering_enabled and in_roi and dwell_seconds >= settings.loitering_seconds:
                event_type = "loitering"
            else:
                event_type = "stranger"
            is_alert = True
        else:
            event_type = "known"
            is_alert = False

        return {
            "track_id": track_id,
            "person_id": person_id,
            "person_box": person_box,
            "face_box": face_box,
            "face_crop": face_crop,
            "name": name,
            "role": role,
            "category": category,
            "event_type": event_type,
            "similarity": sim,
            "is_stranger": is_alert,
            "is_live": is_live,
            "liveness_score": liveness_score,
            "quality_score": quality_score,
            "dwell_seconds": dwell_seconds,
            "in_roi": in_roi,
        }

    def process_frame(
        self,
        frame: np.ndarray,
        camera_id: int = 1,
        roi_polygon: list[list[float]] | None = None,
    ) -> list[dict]:
        h, w = frame.shape[:2]
        detections = []
        matched_face_boxes: list[tuple[int, int, int, int]] = []

        # 1. Nhan dien khuon mat (InsightFace hoac OpenCV Fallback)
        if self.mode == "insightface_arcface" and self.face_app is not None:
            faces = self.face_app.get(frame)
            for f in faces:
                fx1, fy1, fx2, fy2 = [max(0, int(v)) for v in f.bbox]
                fx2, fy2 = min(w, fx2), min(h, fy2)
                if fx2 - fx1 < 24 or fy2 - fy1 < 24:
                    continue
                fw, fh = fx2 - fx1, fy2 - fy1
                px1 = max(8, fx1 - int(fw * 1.2))
                py1 = max(8, fy1 - int(fh * 0.35))
                px2 = min(w - 8, fx2 + int(fw * 1.2))
                py2 = min(h - 8, fy2 + int(fh * 4.2))
                det = self._build_detection(
                    frame, camera_id, (fx1, fy1, fx2, fy2), (px1, py1, px2, py2), f.normed_embedding, roi_polygon
                )
                detections.append(det)
                matched_face_boxes.append((px1, py1, px2, py2))
        elif self.mode == "opencv_yunet_sface" and self.yunet is not None and self.sface is not None:
            self.yunet.setInputSize((w, h))
            _, faces = self.yunet.detect(frame)
            if faces is not None:
                for f in faces:
                    fx1, fy1, fw, fh = [max(0, int(v)) for v in f[:4]]
                    fx2, fy2 = min(w, fx1 + fw), min(h, fy1 + fh)
                    if fw < 24 or fh < 24:
                        continue
                    px1 = max(8, fx1 - int(fw * 1.15))
                    py1 = max(8, fy1 - int(fh * 0.35))
                    px2 = min(w - 8, fx2 + int(fw * 1.15))
                    py2 = min(h - 8, fy2 + int(fh * 4.0))
                    aligned = self.sface.alignCrop(frame, f)
                    feat = self.sface.feature(aligned).flatten().astype(np.float32)
                    norm = np.linalg.norm(feat)
                    if norm > 0:
                        feat = feat / norm
                    det = self._build_detection(
                        frame, camera_id, (fx1, fy1, fx2, fy2), (px1, py1, px2, py2), feat, roi_polygon
                    )
                    detections.append(det)
                    matched_face_boxes.append((px1, py1, px2, py2))
        elif self.face_cascade is not None:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            rects = self.face_cascade.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(48, 48))
            for (fx, fy, fw, fh) in rects:
                fx1, fy1, fx2, fy2 = fx, fy, fx + fw, fy + fh
                px1 = max(8, fx1 - int(fw * 1.1))
                py1 = max(8, fy1 - int(fh * 0.3))
                px2 = min(w - 8, fx2 + int(fw * 1.1))
                py2 = min(h - 8, fy2 + int(fh * 3.8))
                face_raw = frame[fy1:fy2, fx1:fx2].copy()
                emb = self._fallback_embedding(face_raw)
                det = self._build_detection(
                    frame, camera_id, (fx1, fy1, fx2, fy2), (px1, py1, px2, py2), emb, roi_polygon
                )
                detections.append(det)
                matched_face_boxes.append((px1, py1, px2, py2))

        # 2. Chong lot nguoi quay lung / deo khau trang (YOLO Person Detection)
        for pbox in self._detect_persons(frame):
            if any(_box_iou(pbox, fbox) > 0.25 for fbox in matched_face_boxes):
                continue
            px1, py1, px2, py2 = pbox
            in_roi = point_in_roi((px1 + px2) / 2.0, (py1 + py2) / 2.0, roi_polygon, w, h)
            if not in_roi:
                continue
            track_id, dwell_seconds = self._assign_track(camera_id, pbox)
            ev_type = "loitering" if (settings.loitering_enabled and dwell_seconds >= settings.loitering_seconds) else "person_no_face"
            crop = frame[max(0, py1):min(h, py2), max(0, px1):min(w, px2)].copy()
            detections.append({
                "track_id": track_id,
                "person_box": pbox,
                "face_box": (px1, py1, px2, min(py2, py1 + max(40, (py2 - py1) // 3))),
                "face_crop": crop,
                "name": "Người chưa lộ mặt",
                "category": "stranger",
                "event_type": ev_type,
                "similarity": 0.0,
                "is_stranger": True,
                "is_live": True,
                "liveness_score": 1.0,
                "quality_score": score_face_quality(crop),
                "dwell_seconds": dwell_seconds,
                "in_roi": True,
            })

        # 3. AI Phat hien som Chay / Khoi (Fire & Smoke)
        for fire in self.fire_smoke.detect(frame, camera_id=camera_id):
            fx1, fy1, fx2, fy2 = fire["box"]
            crop = frame[max(0, fy1):min(h, fy2), max(0, fx1):min(w, fx2)].copy()
            detections.append({
                "track_id": 99,
                "person_box": fire["box"],
                "face_box": fire["box"],
                "face_crop": crop,
                "name": "Cháy / Khói sớm",
                "category": "hazard",
                "event_type": "fire_smoke",
                "similarity": fire["confidence"],
                "is_stranger": True,
                "is_live": True,
                "liveness_score": 1.0,
                "quality_score": 90.0,
                "dwell_seconds": 0.0,
                "in_roi": True,
            })

        # 4. Behavior & Workplace Compliance AI (Ngat xiu, Thu nuoi, Dien thoai, Ngu guc, Roi vi tri)
        try:
            beh_dets = self.behavior.analyze(frame, camera_id=camera_id, face_detections=detections, yolo_model=self.yolo_model)
            detections.extend(beh_dets)
        except Exception:
            pass

        return detections
