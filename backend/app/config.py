import os
import secrets

from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
ESP32_STREAM_URL = os.getenv("ESP32_STREAM_URL", "")
MOTION_ENABLED = os.getenv("MOTION_ENABLED", "true").lower() == "true"
MOTION_CHECK_INTERVAL = float(os.getenv("MOTION_CHECK_INTERVAL", "0.5"))  # seconds between compared frames
MOTION_PIXEL_THRESHOLD = int(os.getenv("MOTION_PIXEL_THRESHOLD", "25"))  # 0-255 brightness change that counts
MOTION_MIN_AREA = float(os.getenv("MOTION_MIN_AREA", "0.02"))  # fraction of the image that must change
MOTION_COOLDOWN = float(os.getenv("MOTION_COOLDOWN", "10"))  # seconds between alerts
CORS_ORIGIN = os.getenv("CORS_ORIGIN", "http://localhost:5173")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PHOTO_DIR = os.path.join(BASE_DIR, "storage", "photos")
OFFSET_FILE = os.path.join(BASE_DIR, "storage", "telegram_offset.txt")
DB_PATH = os.path.join(BASE_DIR, "storage", "events.db")

os.makedirs(PHOTO_DIR, exist_ok=True)

# Login: fail closed - with no DASHBOARD_PASSWORD set, nobody can log in.
DASHBOARD_USER = os.getenv("DASHBOARD_USER", "admin")
DASHBOARD_PASSWORD = os.getenv("DASHBOARD_PASSWORD", "")
SESSION_SECRET = os.getenv("SESSION_SECRET", "") or secrets.token_urlsafe(32)  # unset = logins reset on restart
SESSION_HOURS = int(os.getenv("SESSION_HOURS", "12"))
MAX_FAILED_LOGINS = int(os.getenv("MAX_FAILED_LOGINS", "5"))
LOCKOUT_SECONDS = int(os.getenv("LOCKOUT_SECONDS", "300"))
AUDIT_LOG = os.path.join(BASE_DIR, "storage", "audit.log")
FRONTEND_DIST = os.path.join(os.path.dirname(BASE_DIR), "frontend", "dist")
