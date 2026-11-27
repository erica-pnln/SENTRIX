"""SENTRIX - Secure Entry & Recognition Tracking Intelligence System."""
import csv
import io
import os
import threading
import time
import webbrowser
from functools import wraps

from flask import (Flask, Response, jsonify, redirect, render_template, request,
                   send_from_directory, session, url_for)
from werkzeug.security import check_password_hash

import config
import notifier
from camera import Camera
from database import Database
from face_engine import FaceEngine

app = Flask(__name__)
app.secret_key = config.SECRET_KEY
db = Database()
engine = FaceEngine()
camera = Camera(engine, db)
os.makedirs(config.PHOTO_DIR, exist_ok=True)
os.makedirs(config.SNAPSHOT_DIR, exist_ok=True)


def err(message, code=400):
    return jsonify({"error": message}), code


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("admin_id"):
            if request.path.startswith("/api/"):
                return err("Please log in again.", 401)
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper


# ---------------- auth ----------------
@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        admin = db.get_admin(request.form.get("username", "").strip())
        if admin and check_password_hash(admin["password_hash"], request.form.get("password", "")):
            session.clear()
            session["admin_id"], session["admin_name"] = admin["id"], admin["username"]
            return redirect(url_for("index"))
        error = "Wrong username or password."
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    camera.stop()
    session.clear()
    return redirect(url_for("login"))


# ---------------- pages & media ----------------
@app.route("/")
@login_required
def index():
    return render_template("index.html", samples=config.SAMPLES_PER_PERSON, admin=session.get("admin_name"))


@app.route("/video_feed")
@login_required
def video_feed():
    return Response(camera.stream(), mimetype="multipart/x-mixed-replace; boundary=frame")


@app.route("/snapshots/<path:filename>")
@login_required
def snapshots(filename):
    return send_from_directory(config.SNAPSHOT_DIR, filename)


@app.route("/photos/<path:filename>")
@login_required
def photos(filename):
    return send_from_directory(config.PHOTO_DIR, filename)


# ---------------- camera ----------------
@app.post("/api/camera/start")
@login_required
def camera_start():
    mode = (request.get_json(silent=True) or {}).get("mode", "live")
    if mode not in ("live", "register"):
        return err("Invalid mode")
    if mode == "live":
        camera.reload_gallery()
    ok, msg = camera.start(mode)
    return jsonify({"ok": True, "message": msg}) if ok else err(msg, 500)


@app.post("/api/camera/stop")
@login_required
def camera_stop():
    camera.stop()
    return jsonify({"ok": True})


@app.post("/api/door/close")
@login_required
def door_close():
    if not camera.close_door():
        return err("The simulated door is not open.", 409)
    return jsonify({"ok": True, "door": camera.door_status()})


@app.get("/api/status")
@login_required
def status():
    alert = camera.latest_alert
    latest = None
    if alert:
        latest = {k: v for k, v in alert.items() if k != "ts"}
        latest["age"] = round(time.time() - alert["ts"], 1)
    return jsonify({
        "running": camera.running, "mode": camera.mode, "fps": round(camera.fps, 1),
        "faces": camera.detections, "latest_alert": latest, "error": camera.error,
        "door": camera.door_status(),
    })


@app.get("/api/stats")
@login_required
def stats():
    return jsonify({**db.stats(), "telegram": notifier.is_enabled(), "recent": db.list_access_logs(limit=8)})


# ---------------- admin area: register / manage people ----------------
@app.post("/api/admin/capture")
@login_required
def admin_capture():
    d = request.get_json(silent=True) or {}
    id_number = str(d.get("id_number", "")).strip()
    full_name = " ".join(str(d.get("full_name", "")).split())
    role = " ".join(str(d.get("role", "")).split())
    if not full_name or not id_number:
        return err("Full name and ID number are required.")
    if len(full_name) > 120 or len(id_number) > 50 or len(role) > 80:
        return err("One of the fields is too long.")

    existing = db.get_person_by_idnumber(id_number)
    if existing and existing["full_name"].lower() != full_name.lower():
        return err(f"ID {id_number} already belongs to {existing['full_name']}.")

    ok, msg, emb, photo = camera.capture_face()
    if not ok:
        return err(msg)

    pid, meta, _ = engine.identify(emb)           # same face already registered under another ID?
    if pid is not None and meta["id_number"] != id_number:
        return err(f"This face is already registered as {meta['name']} (ID {meta['id_number']}).")

    created = existing is None
    person_id = db.add_person(id_number, full_name, role) if created else existing["id"]
    db.add_embedding(person_id, emb)
    if photo and (created or not existing["photo"]):
        fname = f"person_{person_id}.jpg"
        with open(os.path.join(config.PHOTO_DIR, fname), "wb") as fh:
            fh.write(photo)
        db.set_photo(person_id, fname)
    camera.reload_gallery()
    return jsonify({"ok": True, "person_id": person_id, "new_person": created, "samples": db.sample_count(person_id)})


@app.get("/api/persons")
@login_required
def persons():
    return jsonify(db.list_persons())


@app.put("/api/persons/<int:person_id>")
@login_required
def update_person(person_id):
    d = request.get_json(silent=True) or {}
    full_name = " ".join(str(d.get("full_name", "")).split())
    role = " ".join(str(d.get("role", "")).split())
    if not full_name:
        return err("Full name is required.")
    if not db.get_person(person_id):
        return err("Person not found.", 404)
    db.update_person(person_id, full_name, role, bool(d.get("active", True)))
    camera.reload_gallery()
    return jsonify({"ok": True})


@app.delete("/api/persons/<int:person_id>")
@login_required
def delete_person(person_id):
    p = db.get_person(person_id)
    if p and p["photo"]:
        path = os.path.join(config.PHOTO_DIR, os.path.basename(p["photo"]))
        if os.path.exists(path):
            os.remove(path)
    db.delete_person(person_id)
    camera.reload_gallery()
    return jsonify({"ok": True})


@app.post("/api/admin/password")
@login_required
def change_password():
    d = request.get_json(silent=True) or {}
    admin = db.get_admin_by_id(session["admin_id"])
    if not admin or not check_password_hash(admin["password_hash"], d.get("current", "")):
        return err("Current password is wrong.")
    new = d.get("new", "")
    if len(new) < 6:
        return err("New password must be at least 6 characters.")
    db.set_admin_password(admin["id"], new)
    return jsonify({"ok": True})


# ---------------- access log ----------------
@app.get("/api/access-logs")
@login_required
def access_logs():
    return jsonify(db.list_access_logs(request.args.get("q", "").strip(), request.args.get("date", "").strip()))


@app.get("/api/access-logs/export")
@login_required
def access_logs_export():
    rows = db.list_access_logs(request.args.get("q", "").strip(), request.args.get("date", "").strip(), limit=100000)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Entered At", "Door Closed At", "ID Number", "Full Name", "Confidence"])
    for r in rows:
        closed_at = r["door_closed_at"] or ("OPEN" if r["door_open"] else "")
        w.writerow([r["created_at"], closed_at, r["id_number"], r["full_name"],
                    f"{float(r['score']) * 100:.0f}%"])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=outsider_track_access_log.csv"})


# ---------------- intruder alerts ----------------
@app.get("/api/alerts")
@login_required
def alerts():
    return jsonify(db.list_alerts())


def _remove_snapshot(row):
    path = os.path.join(config.SNAPSHOT_DIR, os.path.basename(row["snapshot"]))
    if os.path.exists(path):
        os.remove(path)


@app.delete("/api/alerts/<int:alert_id>")
@login_required
def delete_alert(alert_id):
    row = db.get_alert(alert_id)
    if row:
        _remove_snapshot(row)
    db.delete_alert(alert_id)
    return jsonify({"ok": True})


@app.delete("/api/alerts")
@login_required
def clear_alerts():
    for row in db.list_alerts(100000):
        _remove_snapshot(row)
    db.clear_alerts()
    return jsonify({"ok": True})


@app.post("/api/notify/test")
@login_required
def notify_test():
    if not notifier.is_enabled():
        return err("Telegram is not configured. Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in config.py.")
    ok = notifier.send_text("SENTRIX: test message. Security notifications are working.")
    return jsonify({"ok": True}) if ok else err("Telegram rejected the message. Check the token and chat id.", 502)


if __name__ == "__main__":
    url = f"http://{config.HOST}:{config.PORT}"
    print("=" * 60)
    print("  SENTRIX - Secure Entry & Recognition Tracking Intelligence System")
    print(f"  Open {url}")
    print("=" * 60)
    threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host=config.HOST, port=config.PORT, threaded=True, debug=False, use_reloader=False)
