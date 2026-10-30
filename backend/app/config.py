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

# AI classification (person / vehicle / animal) on the frame where motion was seen.
AI_ENABLED = os.getenv("AI_ENABLED", "true").lower() == "true"
AI_MIN_SCORE = float(os.getenv("AI_MIN_SCORE", "0.5"))  # 0-1 confidence needed to count a detection
# Which kinds of motion raise an alert. Remove "motion" to ignore anything the AI can't name (fewest false alarms).
ALERT_ON = {a.strip() for a in os.getenv("ALERT_ON", "person,vehicle,animal,motion").split(",") if a.strip()}
TELEGRAM_ALERTS = os.getenv("TELEGRAM_ALERTS", "true").lower() == "true"  # backend sends its own Telegram alerts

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

MODEL_PATH = os.path.join(BASE_DIR, "storage", "models", "ssd_mobilenet_v1_12.onnx")
MODEL_URL = "https://github.com/onnx/models/raw/main/validated/vision/object_detection_segmentation/ssd-mobilenetv1/model/ssd_mobilenet_v1_12.onnx"
