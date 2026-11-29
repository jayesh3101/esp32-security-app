import asyncio
import os
import ssl
import traceback
from datetime import datetime, timezone

import httpx
import truststore

from . import config
from .db import save_event

TELEGRAM_API = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}"
TELEGRAM_FILE_API = f"https://api.telegram.org/file/bot{config.TELEGRAM_BOT_TOKEN}"


def _read_offset() -> int:
    if os.path.exists(config.OFFSET_FILE):
        with open(config.OFFSET_FILE) as f:
            content = f.read().strip()
            return int(content) if content else 0
    return 0


def _write_offset(offset: int) -> None:
    with open(config.OFFSET_FILE, "w") as f:
        f.write(str(offset))


async def _download_photo(client: httpx.AsyncClient, file_id: str) -> str:
    resp = await client.get(f"{TELEGRAM_API}/getFile", params={"file_id": file_id})
    file_path = resp.json()["result"]["file_path"]
    photo_resp = await client.get(f"{TELEGRAM_FILE_API}/{file_path}")
    filename = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')}.jpg"
    with open(os.path.join(config.PHOTO_DIR, filename), "wb") as f:
        f.write(photo_resp.content)
    return filename


async def poll_telegram(on_event) -> None:
    """Long-polls the existing Telegram bot for the alerts the ESP32 already sends.

    Reads the same bot the device posts to today; no firmware changes involved.
    """
    if not config.TELEGRAM_BOT_TOKEN:
        print("TELEGRAM_BOT_TOKEN not set, skipping Telegram polling.")
        return

    offset = _read_offset()
    # Corporate TLS-inspecting proxy: trust the Windows cert store, not certifi's bundle.
    ssl_context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    async with httpx.AsyncClient(timeout=35, verify=ssl_context) as client:
        while True:
            try:
                resp = await client.get(
                    f"{TELEGRAM_API}/getUpdates",
                    params={"offset": offset, "timeout": 30},
                )
                data = resp.json()
                for update in data.get("result", []):
                    offset = update["update_id"] + 1
                    message = update.get("message", {})
                    chat_id = str(message.get("chat", {}).get("id", ""))
                    if config.TELEGRAM_CHAT_ID and chat_id != str(config.TELEGRAM_CHAT_ID):
                        continue

                    photos = message.get("photo")
                    caption = message.get("caption") or message.get("text") or ""
                    photo_filename = None
                    if photos:
                        largest = photos[-1]
                        photo_filename = await _download_photo(client, largest["file_id"])

                    if photos or caption:
                        event = save_event(caption=caption, photo_filename=photo_filename)
                        await on_event(event)
                _write_offset(offset)
            except Exception:
                traceback.print_exc()
                await asyncio.sleep(5)
