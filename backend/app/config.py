import os

from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
ESP32_STREAM_URL = os.getenv("ESP32_STREAM_URL", "")
CORS_ORIGIN = os.getenv("CORS_ORIGIN", "http://localhost:5173")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PHOTO_DIR = os.path.join(BASE_DIR, "storage", "photos")
OFFSET_FILE = os.path.join(BASE_DIR, "storage", "telegram_offset.txt")
DB_PATH = os.path.join(BASE_DIR, "storage", "events.db")

os.makedirs(PHOTO_DIR, exist_ok=True)
