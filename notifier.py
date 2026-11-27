"""Optional Telegram notification to security. Silent no-op when no token is configured."""
import config


def is_enabled():
    return bool(config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID)


def _post(method, data, files=None):
    import requests  # imported lazily so the app runs even if requests is missing
    url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/{method}"
    r = requests.post(url, data=data, files=files, timeout=12)
    return r.ok


def send_alert(photo_path, caption):
    """Send the intruder snapshot with a caption. Returns True on success."""
    if not is_enabled():
        return False
    try:
        with open(photo_path, "rb") as f:
            return _post("sendPhoto", {"chat_id": config.TELEGRAM_CHAT_ID, "caption": caption}, {"photo": f})
    except Exception as exc:
        print("[telegram] failed:", exc)
        return False


def send_text(text):
    if not is_enabled():
        return False
    try:
        return _post("sendMessage", {"chat_id": config.TELEGRAM_CHAT_ID, "text": text})
    except Exception as exc:
        print("[telegram] failed:", exc)
        return False
