# SENTRIX
**Secure Entry & Recognition Tracking Intelligence System**

SENTRIX is an AI face-recognition access monitor for a vault or safe room.
The laptop camera watches the entrance. Registered people are identified by name and ID and logged with the time.
Anyone else triggers an intruder alarm.

## Technology
| Layer | Tech |
|---|---|
| Backend | Python 3, Flask |
| Face detection | OpenCV YuNet |
| Face recognition | OpenCV SFace (128-number face signature, cosine similarity) |
| Video | OpenCV + MJPEG live stream to the browser |
| Database | Laragon MySQL/MariaDB (automatic SQLite fallback) |
| Frontend | HTML, CSS, JavaScript |
| Alarm | Browser access chime and intruder siren + flashing alert, snapshot, optional Telegram message |
| Door | Software-only simulated open/close state; no physical lock is connected |

## Quick start (Windows + Laragon)
1. Install **Python 3.10+** (tick "Add Python to PATH").
2. Start **Laragon** and click *Start All* (MySQL must be running). No Laragon? It still works: the app falls back to SQLite.
3. Double-click **run.bat**. The first run installs packages and downloads the two AI models (internet needed once).
4. Your browser opens http://127.0.0.1:5000
5. Sign in with **admin / admin123**, then change the password in *Admin Area*.

Manual start: `pip install -r requirements.txt` then `python app.py`.
If the models cannot download automatically, run `python download_models.py`, or download the two `.onnx` files
(links are printed on screen) and put them in the `models/` folder.

## How to use
1. **Admin Area**: type full name + ID number (+ role), press *Open Camera*, then *Scan & Register Face*.
   Follow the on-screen prompts. 8 samples are saved from different angles, plus a profile photo.
2. **Live Monitor**: press *Start Live Camera*.
   - Registered person: green box with name + ID, access chime, and a simulated door-open state. Press *Close Door* to record its close time; the camera keeps monitoring.
   - If a registered and unregistered person are both visible, access is held and the intruder siren sounds.
   - Unregistered person: red "INTRUDER" box, siren, snapshot saved, alarm logged, Telegram sent (if set up).
3. **Access Log**: who entered, entry time, door-close time, and confidence. Search, filter by date, export CSV.
4. **Intruder Log**: snapshots of every alarm.

Revoke someone's access without deleting them: *Admin Area -> Edit -> uncheck "Access allowed"*.

## Database (Laragon MySQL: database `outsider_track`, created automatically)
`admins`, `persons`, `face_embeddings`, `access_logs` (entry and door-close timestamps), `intruder_alerts`. Open them in HeidiSQL to show the class.

## Telegram alerts (optional)
1. Telegram -> @BotFather -> `/newbot` -> copy the token.
2. Send any message to your bot, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy your `chat id`.
3. Put both in `config.py` (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`), restart, and press *Send test message* in Admin Area.

## Settings (config.py)
- `MATCH_THRESHOLD` (default 0.363): higher = stricter, fewer false matches; lower = more forgiving.
- `INTRUDER_FRAMES`, `ALERT_COOLDOWN`: alarm sensitivity.
- `CAMERA_INDEX`: set this to the working camera index (often 0; some devices use 1 or higher).
- `SECRET_KEY`, default admin password: change before presenting.

## Troubleshooting
- **Cannot open camera**: close Zoom/Teams/other apps using it, allow camera access in Windows Privacy settings.
- **Person not recognized**: register again in the same lighting as the demo; face the light; add more samples.
- **Wrong person matched**: raise `MATCH_THRESHOLD` (e.g. 0.45).
- **No siren sound**: click *Start Live Camera* first (browsers need a click before playing sound) and check the bell button is not muted.

## Limitations (good to mention in class)
- Accuracy depends on lighting and camera quality.
- A photo or phone screen of a registered person may fool basic face recognition. Liveness detection (anti-spoofing) is a future improvement.
- Door open/close is only simulated in software; controlling a real lock requires compatible hardware and safety mechanisms.
- With one camera the log means "detected at the vault door", not a confirmed entry or exit.
- For real security use, combine with other safeguards (card, PIN, physical lock).

## Project structure
```
app.py            routes, login, API
camera.py         camera thread, recognition, access log, intruder alarm
face_engine.py    YuNet + SFace
database.py       MySQL / SQLite
notifier.py       Telegram alert (optional)
config.py         settings
templates/        login.html, index.html
static/           css/style.css, js/app.js
models/ snapshots/ photos/
```
