import httpx

from . import config


async def send_telegram_photo(caption: str, photo: bytes) -> None:
    """Sends our own (real-motion-only) alert to Telegram. Never raises: a failed notification must not break detection."""
    if not (config.TELEGRAM_ALERTS and config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID):
        return
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendPhoto",
                data={"chat_id": config.TELEGRAM_CHAT_ID, "caption": caption},
                files={"photo": ("alert.jpg", photo, "image/jpeg")},
            )
            if resp.status_code != 200:
                print(f"Telegram alert failed: HTTP {resp.status_code} {resp.text[:200]}")
    except Exception as exc:
        print(f"Telegram alert failed: {exc!r}")
