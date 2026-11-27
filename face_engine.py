"""AI core: YuNet (face detection) + SFace (face recognition), both from OpenCV."""
import threading

import cv2
import numpy as np

import config
from download_models import ensure_models


def _normalize(v):
    v = np.asarray(v, dtype=np.float32).flatten()
    n = np.linalg.norm(v)
    return v / n if n > 0 else v


class FaceEngine:
    def __init__(self):
        ensure_models()
        self.detector = cv2.FaceDetectorYN.create(
            config.DETECTOR_MODEL, "", (config.FRAME_WIDTH, config.FRAME_HEIGHT),
            config.DETECT_SCORE, 0.3, 5000,
        )
        self.recognizer = cv2.FaceRecognizerSF.create(config.RECOGNIZER_MODEL, "")
        self._lock = threading.Lock()
        self._matrix = np.zeros((0, 128), dtype=np.float32)
        self._ids = []
        self._meta = []

    # ---------- detection / embedding ----------
    def detect(self, frame):
        h, w = frame.shape[:2]
        self.detector.setInputSize((w, h))
        _, faces = self.detector.detect(frame)
        return [] if faces is None else list(faces)

    def embed(self, frame, face):
        aligned = self.recognizer.alignCrop(frame, face)
        return _normalize(self.recognizer.feature(aligned))

    # ---------- gallery (registered faces) ----------
    def set_gallery(self, rows):
        """rows: list of (person_id, meta_dict, embedding)"""
        with self._lock:
            if rows:
                self._matrix = np.stack([_normalize(r[2]) for r in rows])
                self._ids = [r[0] for r in rows]
                self._meta = [r[1] for r in rows]
            else:
                self._matrix = np.zeros((0, 128), dtype=np.float32)
                self._ids, self._meta = [], []

    def identify(self, emb):
        """Returns (person_id, meta, score). person_id is None when nobody matches."""
        with self._lock:
            if len(self._ids) == 0:
                return None, None, 0.0
            sims = self._matrix @ emb
            i = int(np.argmax(sims))
            score = float(sims[i])
            if score >= config.MATCH_THRESHOLD:
                return self._ids[i], self._meta[i], score
            return None, None, score
