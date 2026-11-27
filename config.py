"""SENTRIX settings. Edit this file to match your setup."""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ---------------- Login ----------------
# The first admin account is created automatically on first run. CHANGE THE PASSWORD after logging in
# (Admin Area -> Change password) and change SECRET_KEY below.
DEFAULT_ADMIN_USER = "admin"
DEFAULT_ADMIN_PASSWORD = "admin123"
SECRET_KEY = "change-this-secret-key-before-presenting"

# ---------------- Database ----------------
# "mysql"  -> Laragon MySQL/MariaDB (falls back to SQLite automatically if MySQL is not running)
# "sqlite" -> single local file, no setup needed
DB_TYPE = "mysql"
MYSQL = {
    "host": "127.0.0.1",
    "port": 3306,
    "user": "root",
    "password": "",                    # Laragon default is an empty password
    "database": "outsider_track",      # created automatically
}
SQLITE_PATH = os.path.join(BASE_DIR, "outsider_track.db")

# ---------------- Camera (laptop webcam) ----------------
CAMERA_INDEX = 1                     # Set to the working camera index on this computer
FRAME_WIDTH = 640
FRAME_HEIGHT = 480
JPEG_QUALITY = 80

# ---------------- AI models (OpenCV Zoo, downloaded automatically) ----------------
MODELS_DIR = os.path.join(BASE_DIR, "models")
DETECTOR_MODEL = os.path.join(MODELS_DIR, "face_detection_yunet_2023mar.onnx")
RECOGNIZER_MODEL = os.path.join(MODELS_DIR, "face_recognition_sface_2021dec.onnx")

DETECT_SCORE = 0.85                    # minimum confidence to count something as a face
MATCH_THRESHOLD = 0.363                # cosine similarity; higher = stricter (SFace default 0.363)

# ---------------- Alarm / logging behaviour ----------------
INTRUDER_FRAMES = 6                    # unknown face must be seen this many frames in a row before alarm
ALERT_COOLDOWN = 10                    # seconds between two intruder alarms
SNAPSHOT_DIR = os.path.join(BASE_DIR, "snapshots")
PHOTO_DIR = os.path.join(BASE_DIR, "photos")

# ---------------- Telegram notification to security (optional) ----------------
# 1) Message @BotFather on Telegram -> /newbot -> copy the token
# 2) Send any message to your bot, then open https://api.telegram.org/bot<TOKEN>/getUpdates to find your chat id
# Leave empty to disable (siren + logs still work).
TELEGRAM_BOT_TOKEN = ""
TELEGRAM_CHAT_ID = ""

# ---------------- Registration quality ----------------
MIN_FACE_SIZE = 90                     # pixels
MIN_SHARPNESS = 30.0                   # Laplacian variance; lower = blurrier
SAMPLES_PER_PERSON = 8

# ---------------- Web server ----------------
HOST = "127.0.0.1"
PORT = 5000
