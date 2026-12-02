# loads settings from .env so no ips or credentials are hardcoded
import os
from pathlib import Path

from dotenv import load_dotenv, set_key

# project root is two levels above this file (src/utils -> project)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = PROJECT_ROOT / ".env"

# read .env once at import; missing file is fine, defaults below apply
load_dotenv(ENV_PATH)


# returns a string setting, or the default when unset or blank
def get_str(key, default=""):
    value = os.getenv(key, "").strip()
    return value if value else default


# returns an integer setting, falling back to the default on bad input
def get_int(key, default):
    try:
        return int(get_str(key, str(default)))
    except ValueError:
        return default


# network scan settings; an empty scan range means auto-detect
SCAN_RANGE = get_str("SCAN_RANGE")
PING_COUNT = get_int("PING_COUNT", 4)
PING_TIMEOUT_MS = get_int("PING_TIMEOUT_MS", 1000)
SCAN_THREADS = get_int("SCAN_THREADS", 64)

# local database location, relative paths resolve from the project root
DB_PATH = PROJECT_ROOT / get_str("DB_PATH", "data/history.db")

# smtp settings for email notifications
SMTP_HOST = get_str("SMTP_HOST")
SMTP_PORT = get_int("SMTP_PORT", 587)
SMTP_USER = get_str("SMTP_USER")
SMTP_PASSWORD = get_str("SMTP_PASSWORD")
ALERT_EMAIL_TO = get_str("ALERT_EMAIL_TO")


# writes the email settings to .env and updates the live values so they apply without a restart
def save_email_settings(host, port, user, password, recipient):
    global SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, ALERT_EMAIL_TO
    values = {
        "SMTP_HOST": host.strip(),
        "SMTP_PORT": str(port).strip(),
        "SMTP_USER": user.strip(),
        "SMTP_PASSWORD": password,
        "ALERT_EMAIL_TO": recipient.strip(),
    }
    ENV_PATH.touch(exist_ok=True)
    for key, value in values.items():
        set_key(str(ENV_PATH), key, value)
    SMTP_HOST = values["SMTP_HOST"]
    SMTP_PORT = int(values["SMTP_PORT"]) if values["SMTP_PORT"].isdigit() else 587
    SMTP_USER = values["SMTP_USER"]
    SMTP_PASSWORD = values["SMTP_PASSWORD"]
    ALERT_EMAIL_TO = values["ALERT_EMAIL_TO"]
