"""Per-user Telegram alerts.

A signed-in user taps "Connect Telegram" in the app and gets a link  t.me/<bot>?start=<one-time code>.
Opening it and pressing Start makes Telegram send us "/start <code>"; we then remember that chat for the
user and send photo alerts for THEIR cameras only. "/stop" in the chat (or the app's Disconnect) unlinks.
"""
import asyncio
import os
import secrets
import time
import traceback

import httpx

from . import config, db

CODE_SECONDS = 900
OFFSET_FILE = os.path.join(config.BASE_DIR, "storage", "telegram_link_offset.txt")

bot_username: str | None = None
_codes: dict[str, tuple[int, float]] = {}  # code -> (user id, expires at)


async def _api(method: str, data: dict | None = None, files: dict | None = None, timeout: float = 35) -> dict:
    """One Telegram Bot API call. (Tests replace this function.)"""
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(
            f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/{method}", data=data, files=files
        )
        return resp.json()


def available() -> bool:
    return bool(config.TELEGRAM_BOT_TOKEN) and not config.LEGACY_TELEGRAM_POLLER and bot_username is not None


def make_link(user_id: int) -> str:
    now = time.time()
    for code in [c for c, (uid, exp) in _codes.items() if exp < now or uid == user_id]:
        del _codes[code]
    code = secrets.token_urlsafe(9)  # letters, digits, - and _ : allowed in a t.me start parameter
    _codes[code] = (user_id, now + CODE_SECONDS)
    return f"https://t.me/{bot_username}?start={code}"


async def send_text(chat_id: str, text: str) -> None:
    try:
        await _api("sendMessage", data={"chat_id": chat_id, "text": text})
    except Exception as exc:
        print(f"Telegram message failed: {exc!r}")


async def handle_update(update: dict) -> None:
    msg = update.get("message") or {}
    chat = msg.get("chat") or {}
    chat_id = str(chat.get("id", ""))
    text = (msg.get("text") or "").strip()
    if not chat_id or chat.get("type") != "private" or not text.startswith("/"):
        return  # ignore groups and ordinary chatter
    command, _, argument = text.partition(" ")
    command = command.split("@")[0].lower()
    if command == "/start":
        entry = _codes.pop(argument.strip(), None) if argument.strip() else None
        if entry and entry[1] > time.time():
            db.set_telegram_chat(entry[0], chat_id)
            await send_text(chat_id, "Connected. Alerts from your cameras will arrive here. Send /stop to disconnect.")
        else:
            await send_text(chat_id, "This link is invalid or has expired. Open the app and tap Connect Telegram again.")
    elif command == "/stop":
        uid = db.user_id_by_chat(chat_id)
        if uid is not None:
            db.set_telegram_chat(uid, None)
            await send_text(chat_id, "Disconnected. You will not get alerts here any more.")
        else:
            await send_text(chat_id, "This chat is not connected to any account.")
    else:
        await send_text(chat_id, "To get alerts, open the app and tap Connect Telegram.")


async def notify_owner(owner_id: int, caption: str, photo: bytes) -> None:
    """Sends an alert photo to the owner's linked chat, if any. Never raises."""
    if not (config.USER_TELEGRAM_ALERTS and available()):
        return
    chat_id = db.get_telegram_chat(owner_id)
    if not chat_id:
        return
    try:
        result = await _api(
            "sendPhoto",
            data={"chat_id": chat_id, "caption": caption[:900]},
            files={"photo": ("alert.jpg", photo, "image/jpeg")},
            timeout=30,
        )
        if not result.get("ok") and result.get("error_code") in (400, 403):
            db.set_telegram_chat(owner_id, None)  # user blocked the bot / chat is gone: stop trying
            print(f"Telegram chat for user {owner_id} unlinked: {result.get('description')}")
    except Exception as exc:
        print(f"Telegram alert failed: {exc!r}")


def _read_offset() -> int | None:
    try:
        with open(OFFSET_FILE) as f:
            return int(f.read().strip() or 0)
    except (OSError, ValueError):
        return None


def _write_offset(offset: int) -> None:
    with open(OFFSET_FILE, "w") as f:
        f.write(str(offset))


async def poll_link_updates() -> None:
    """Long-polls the bot for /start and /stop messages. Runs only on the cloud server."""
    global bot_username
    if not config.TELEGRAM_BOT_TOKEN:
        print("TELEGRAM_BOT_TOKEN not set: per-user Telegram alerts are off.")
        return
    while bot_username is None:
        try:
            me = await _api("getMe", timeout=15)
            if me.get("ok"):
                bot_username = me["result"]["username"]
                print(f"Telegram bot @{bot_username} ready for account linking.")
                break
            print(f"Telegram getMe failed: {me.get('description')}")
        except Exception as exc:
            print(f"Telegram getMe failed: {exc!r}")
        await asyncio.sleep(15)

    offset = _read_offset()
    if offset is None:  # first run: skip whatever piled up before, so old chats get no surprise replies
        try:
            backlog = await _api("getUpdates", data={"offset": -1, "timeout": 0}, timeout=15)
            results = backlog.get("result") or []
            offset = results[-1]["update_id"] + 1 if results else 0
        except Exception:
            offset = 0
        _write_offset(offset)

    while True:
        try:
            data = await _api("getUpdates", data={"offset": offset, "timeout": 25})
            if not data.get("ok"):
                print(f"Telegram getUpdates failed: {data.get('description')}")  # e.g. 409: another program polls this bot
                await asyncio.sleep(10)
                continue
            for update in data.get("result", []):
                offset = update["update_id"] + 1
                try:
                    await handle_update(update)
                except Exception:
                    traceback.print_exc()
            _write_offset(offset)
        except Exception:
            traceback.print_exc()
            await asyncio.sleep(5)
