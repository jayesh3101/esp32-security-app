"""Per-user Telegram alerts, tested against a fake Telegram (no network).

    set MOTION_CHECK_INTERVAL=0 & set MOTION_COOLDOWN=0 & python tests/test_telegram.py   (from a temp copy)
"""
import asyncio
import io
import os
import sys
from types import SimpleNamespace

os.environ["DASHBOARD_PASSWORD"] = "adminpass1"
os.environ["MOTION_CHECK_INTERVAL"] = "0"
os.environ["MOTION_COOLDOWN"] = "0"
os.environ["ESP32_STREAM_URL"] = ""
os.environ["TELEGRAM_BOT_TOKEN"] = "test-token"
os.environ["LEGACY_TELEGRAM_POLLER"] = "false"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from app import config, db, telegram_link  # noqa: E402
from app.main import app, devices  # noqa: E402

failures = []
sent = []  # what the fake Telegram received: (method, data)


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {extra}" if extra and not cond else ""))
    if not cond:
        failures.append(name)


async def fake_api(method, data=None, files=None, timeout=35):
    sent.append((method, dict(data or {}), bool(files)))
    return {"ok": True, "result": {}}


telegram_link._api = fake_api
telegram_link.bot_username = "TestBot"

STILL = io.BytesIO()
Image.new("RGB", (320, 240), (90, 90, 90)).save(STILL, "JPEG")
STILL = STILL.getvalue()


def update(chat_id, text, chat_type="private"):
    return {"update_id": 1, "message": {"chat": {"id": chat_id, "type": chat_type}, "text": text}}


def run(coro):
    return asyncio.run(coro)


def photos():
    return [(m, d) for m, d, _ in sent if m == "sendPhoto"]


def main():
    alice, bob, anon, admin = TestClient(app), TestClient(app), TestClient(app), TestClient(app)
    alice.post("/api/register", json={"username": "alice", "password": "alicepass1"})
    bob.post("/api/register", json={"username": "bob", "password": "bobpass123"})
    admin.post("/api/login", json={"username": "admin", "password": "adminpass1"})
    alice_id = db.get_user_by_name("alice").id
    bob_id = db.get_user_by_name("bob").id

    check("alice: telegram available, not linked", alice.get("/api/telegram").json() == {"available": True, "linked": False})
    check("admin: telegram not offered", admin.get("/api/telegram").json()["available"] is False)
    check("admin cannot start a link", admin.post("/api/telegram/link").status_code == 503)
    check("anonymous cannot start a link", anon.post("/api/telegram/link").status_code == 401)

    url = alice.post("/api/telegram/link").json()["url"]
    check("link points at the bot with a code", url.startswith("https://t.me/TestBot?start=") and len(url.split("=")[1]) >= 10, url)
    code = url.split("=")[1]

    # bad / unknown code
    run(telegram_link.handle_update(update(999, "/start NOPE")))
    check("invalid code does not link", db.user_id_by_chat("999") is None)
    check("invalid code gets an explanation", "invalid or has expired" in sent[-1][1]["text"])
    # group chats and chatter are ignored
    n = len(sent)
    run(telegram_link.handle_update(update(555, "/start " + code, chat_type="group")))
    run(telegram_link.handle_update(update(555, "hello there")))
    check("groups and plain chatter ignored", len(sent) == n and db.user_id_by_chat("555") is None)

    # real link
    run(telegram_link.handle_update(update(111, "/start " + code)))
    check("alice's chat is linked", db.get_telegram_chat(alice_id) == "111")
    check("confirmation sent to the chat", sent[-1][1]["chat_id"] == "111" and "Connected" in sent[-1][1]["text"])
    check("api shows linked", alice.get("/api/telegram").json()["linked"] is True)
    check("bob is not linked", bob.get("/api/telegram").json()["linked"] is False)
    run(telegram_link.handle_update(update(222, "/start " + code)))
    check("code is single-use", db.user_id_by_chat("222") is None)

    # alerts reach only the owner
    cam_a = SimpleNamespace(id=7001, name="Gate", owner_id=alice_id)
    cam_b = SimpleNamespace(id=7002, name="Shed", owner_id=bob_id)
    sent.clear()

    async def trigger():
        await devices.handle_frame(cam_a, STILL, forced=True)
        await devices.handle_frame(cam_b, STILL, forced=True)
        await asyncio.sleep(0.5)  # let the background Telegram tasks finish

    run(trigger())
    p = photos()
    check("alice got exactly one photo alert", len(p) == 1 and p[0][1]["chat_id"] == "111", str(p))
    check("alert names the camera", p and "Gate" in p[0][1]["caption"], str(p))
    check("bob (not linked) got nothing", all(d["chat_id"] != "222" for _, d in p))

    # unlink from the app
    check("disconnect from the app works", alice.delete("/api/telegram").status_code == 200 and not db.get_telegram_chat(alice_id))
    sent.clear()
    run(trigger())
    check("no alert after disconnect", photos() == [])

    # relink, then /stop in Telegram
    code2 = alice.post("/api/telegram/link").json()["url"].split("=")[1]
    run(telegram_link.handle_update(update(111, "/start " + code2)))
    check("relinked", db.get_telegram_chat(alice_id) == "111")
    run(telegram_link.handle_update(update(111, "/stop")))
    check("/stop unlinks", db.get_telegram_chat(alice_id) is None)

    # one chat belongs to one account
    c1 = alice.post("/api/telegram/link").json()["url"].split("=")[1]
    run(telegram_link.handle_update(update(333, "/start " + c1)))
    c2 = bob.post("/api/telegram/link").json()["url"].split("=")[1]
    run(telegram_link.handle_update(update(333, "/start " + c2)))
    check("a chat moves to the newest account only", db.get_telegram_chat(bob_id) == "333" and db.get_telegram_chat(alice_id) is None)

    # a blocked bot unlinks itself
    async def blocked(method, data=None, files=None, timeout=35):
        return {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked by the user"}

    telegram_link._api = blocked
    run(telegram_link.notify_owner(bob_id, "x", STILL))
    check("blocked bot unlinks the chat", db.get_telegram_chat(bob_id) is None)

    print("\nFAILED: " + ", ".join(failures) if failures else "\nALL TESTS PASSED")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
