"""Camera thread: reads the laptop camera, runs the AI, draws the overlay, logs access, raises intruder alarms."""
import os
import threading
import time
from datetime import datetime

import cv2

import config
import notifier

FONT = cv2.FONT_HERSHEY_SIMPLEX
GREEN = (100, 220, 80)
RED = (60, 60, 255)
CYAN = (230, 200, 40)


def draw_box(img, x, y, w, h, color, label, text_color):
    L = max(14, int(min(w, h) * 0.22))
    for px, py, dx, dy in ((x, y, 1, 1), (x + w, y, -1, 1), (x, y + h, 1, -1), (x + w, y + h, -1, -1)):
        cv2.line(img, (px, py), (px + dx * L, py), color, 3)
        cv2.line(img, (px, py), (px, py + dy * L), color, 3)
    cv2.rectangle(img, (x, y), (x + w, y + h), color, 1)
    (tw, th), _ = cv2.getTextSize(label, FONT, 0.55, 1)
    top = y - th - 12
    if top < 0:
        top = y + h + 2
    cv2.rectangle(img, (x, top), (x + tw + 10, top + th + 10), color, -1)
    cv2.putText(img, label, (x + 5, top + th + 3), FONT, 0.55, text_color, 1, cv2.LINE_AA)


class Camera:
    def __init__(self, engine, db):
        self.engine, self.db = engine, db
        self.mode = "live"            # "live" (recognize + alarm) or "register" (detect only)
        self.running = False
        self.error = None
        self.fps = 0.0
        self.detections = []
        self.latest_alert = None

        self._thread = None
        self._ctl = threading.Lock()
        self._frame_lock = threading.Lock()
        self._jpeg = None
        self._frame_id = 0
        self._raw = None
        self._faces = []
        self._unknown_streak = 0
        self._last_alert = 0.0
        self._door_lock = threading.Lock()
        self._door_entry = self.db.get_open_access_log() or self.db.get_latest_access_log()
        self._known_latched = bool(self._door_entry and self._door_entry["door_open"])
        self.reload_gallery()

    def reload_gallery(self):
        self.engine.set_gallery(self.db.load_gallery())

    def door_status(self):
        with self._door_lock:
            entry = dict(self._door_entry) if self._door_entry else None
            return {"is_open": bool(entry and entry["door_open"]), "entry": entry}

    def close_door(self):
        with self._door_lock:
            active = self.db.get_open_access_log()
            if not active:
                self._door_entry = self.db.get_latest_access_log()
                return None
            self._door_entry = self.db.close_access_log(active["id"])
            return self._door_entry

    # ---------- start / stop ----------
    def start(self, mode):
        with self._ctl:
            self.mode = mode
            if self.running:
                return True, "Camera already running"
            backend = cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY
            cap = cv2.VideoCapture(config.CAMERA_INDEX, backend)
            if not cap.isOpened():
                cap.release()
                self.error = (f"Cannot open the laptop camera (index {config.CAMERA_INDEX}). "
                              "Close other apps using it, allow camera access, or change CAMERA_INDEX in config.py.")
                return False, self.error
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, config.FRAME_WIDTH)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config.FRAME_HEIGHT)
            self.error = None
            self.running = True
            self._unknown_streak = 0
            self._jpeg, self._raw, self._faces, self.detections = None, None, [], []
            self._thread = threading.Thread(target=self._loop, args=(cap,), daemon=True)
            self._thread.start()
            return True, "Camera started"

    def stop(self):
        with self._ctl:
            self.running = False
            t = self._thread
        if t:
            t.join(timeout=3)
        self.detections, self.fps = [], 0.0

    # ---------- main loop ----------
    def _loop(self, cap):
        fails, t_prev = 0, time.time()
        try:
            while self.running:
                ok, frame = cap.read()
                if not ok or frame is None:
                    fails += 1
                    if fails > 60:
                        self.error = "The camera stopped sending frames."
                        break
                    time.sleep(0.03)
                    continue
                fails = 0

                faces = self.engine.detect(frame)
                out = frame.copy()
                if self.mode == "live":
                    self._process_live(frame, out, faces)
                else:
                    self._process_register(out, faces)
                self._overlay(out)

                ok, buf = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, config.JPEG_QUALITY])
                if ok:
                    with self._frame_lock:
                        self._jpeg = buf.tobytes()
                        self._raw, self._faces = frame, faces
                        self._frame_id += 1

                now = time.time()
                self.fps = 0.9 * self.fps + 0.1 * (1.0 / max(now - t_prev, 1e-3))
                t_prev = now
        except Exception as exc:  # keep the app alive and show the reason in the UI
            self.error = f"Camera loop error: {exc}"
            print("[camera]", exc)
        finally:
            cap.release()
            self.running = False

    def _process_register(self, out, faces):
        self.detections = []
        for f in faces:
            x, y, w, h = [int(v) for v in f[:4]]
            draw_box(out, x, y, w, h, CYAN, "FACE DETECTED", (0, 0, 0))

    def _process_live(self, frame, out, faces):
        dets, intruders, recognized = [], 0, None
        for f in faces:
            x, y, w, h = [int(v) for v in f[:4]]
            emb = self.engine.embed(frame, f)
            pid, meta, score = self.engine.identify(emb)
            if pid is not None:
                label = f"{meta['name']} | ID {meta['id_number']}"
                draw_box(out, x, y, w, h, GREEN, label, (0, 0, 0))
                dets.append({"name": meta["name"], "id_number": meta["id_number"],
                             "score": round(score, 3), "known": True})
                if recognized is None:
                    recognized = (pid, meta, score)
            else:
                intruders += 1
                draw_box(out, x, y, w, h, RED, "INTRUDER", (255, 255, 255))
                dets.append({"name": "Unregistered person", "id_number": "", "score": round(score, 3), "known": False})
        self.detections = dets

        with self._door_lock:
            if recognized and not intruders:
                if not self._known_latched:
                    self._known_latched = True
                    active = self.db.get_open_access_log()
                    if active:
                        self._door_entry = active
                    else:
                        pid, meta, score = recognized
                        self._door_entry = self.db.open_access_log(
                            pid, meta["id_number"], meta["name"], score
                        )
            else:
                self._known_latched = False

        self._unknown_streak = self._unknown_streak + 1 if intruders else 0
        now = time.time()
        if self._unknown_streak >= config.INTRUDER_FRAMES and now - self._last_alert >= config.ALERT_COOLDOWN:
            self._last_alert = now
            self._raise_alert(out, intruders)

        # flashing red border for a few seconds after an alarm
        if self.latest_alert and now - self._last_alert < 4 and int(now * 4) % 2 == 0:
            cv2.rectangle(out, (0, 0), (out.shape[1] - 1, out.shape[0] - 1), RED, 8)

    def _overlay(self, out):
        text = "VAULT CAM  " + datetime.now().strftime("%Y-%m-%d  %H:%M:%S")
        y = out.shape[0] - 12
        cv2.putText(out, text, (10, y), FONT, 0.5, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(out, text, (10, y), FONT, 0.5, (255, 255, 255), 1, cv2.LINE_AA)

    # ---------- events ----------
    def _raise_alert(self, annotated, count):
        try:
            os.makedirs(config.SNAPSHOT_DIR, exist_ok=True)
            fname = "intruder_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".jpg"
            path = os.path.join(config.SNAPSHOT_DIR, fname)
            cv2.imwrite(path, annotated)
            msg = f"{count} unregistered person(s) detected at the vault"
            alert_id = self.db.add_alert(fname, msg)
            self.latest_alert = {
                "id": alert_id, "time": datetime.now().strftime("%H:%M:%S"),
                "snapshot": "/snapshots/" + fname, "message": msg, "ts": time.time(),
            }
            print(f"[ALARM] {msg} -> {fname}")
            if notifier.is_enabled():
                threading.Thread(target=self._notify, args=(alert_id, path, msg), daemon=True).start()
        except Exception as exc:
            print("[alarm] error:", exc)

    def _notify(self, alert_id, path, msg):
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if notifier.send_alert(path, f"INTRUDER ALERT - SENTRIX\n{msg}\n{stamp}"):
            try:
                self.db.mark_notified(alert_id)
            except Exception as exc:
                print("[db] notify flag error:", exc)

    # ---------- registration capture ----------
    def capture_face(self):
        """Grab the current frame and return (ok, message, embedding, photo_jpeg) after quality checks."""
        with self._frame_lock:
            frame, faces = self._raw, list(self._faces)
        if not self.running or frame is None:
            return False, "The camera is not running yet.", None, None
        if len(faces) == 0:
            return False, "No face detected. Look at the camera.", None, None
        if len(faces) > 1:
            return False, "Only one person should be in front of the camera.", None, None
        f = faces[0]
        x, y, w, h = [int(v) for v in f[:4]]
        H, W = frame.shape[:2]
        if w < config.MIN_FACE_SIZE or h < config.MIN_FACE_SIZE:
            return False, "Move closer to the camera.", None, None
        if x < 0 or y < 0 or x + w > W or y + h > H:
            return False, "Keep your whole face inside the frame.", None, None
        crop = cv2.cvtColor(frame[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY)
        if cv2.Laplacian(crop, cv2.CV_64F).var() < config.MIN_SHARPNESS:
            return False, "Image is blurry. Hold still and check the lighting.", None, None
        # profile photo: face with a margin
        m = int(0.3 * max(w, h))
        photo = frame[max(0, y - m):min(H, y + h + m), max(0, x - m):min(W, x + w + m)]
        ok, buf = cv2.imencode(".jpg", photo, [cv2.IMWRITE_JPEG_QUALITY, 90])
        return True, "ok", self.engine.embed(frame, f), (buf.tobytes() if ok else None)

    # ---------- MJPEG stream ----------
    def stream(self):
        last = -1
        while self.running:
            with self._frame_lock:
                jpg, fid = self._jpeg, self._frame_id
            if jpg is None or fid == last:
                time.sleep(0.01)
                continue
            last = fid
            yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n"
