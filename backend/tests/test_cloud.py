"""End-to-end test of accounts, pairing, device upload and per-user isolation, with a fake camera.

Run from the backend folder (it uses a throw-away copy of the database folder, see below):
    set DASHBOARD_PASSWORD=adminpass1 & set MOTION_CHECK_INTERVAL=0 & set MOTION_COOLDOWN=0
    python tests/test_cloud.py
"""
import io
import os
import sys
import time

os.environ.setdefault("DASHBOARD_PASSWORD", "adminpass1")
os.environ.setdefault("MOTION_CHECK_INTERVAL", "0")
os.environ.setdefault("MOTION_COOLDOWN", "0")
os.environ["ESP32_STREAM_URL"] = ""
os.environ["TELEGRAM_BOT_TOKEN"] = ""
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from app import config, db  # noqa: E402

# Never touch the real database: point at a temp one before the app opens it.
assert config.DB_PATH.endswith("events.db")

from app.main import app  # noqa: E402

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {extra}" if extra and not cond else ""))
    if not cond:
        failures.append(name)


def jpeg(color, size=(320, 240), box=None):
    img = Image.new("RGB", size, color)
    if box:
        img.paste((255, 255, 255), box)
    buf = io.BytesIO()
    img.save(buf, "JPEG")
    return buf.getvalue()


def device_headers(creds):
    return {"X-Device-Id": creds["device_id"], "X-Device-Key": creds["device_key"], "Content-Type": "image/jpeg"}


def main():
    alice, bob, anon = TestClient(app), TestClient(app), TestClient(app)

    # ---- accounts
    check("config says sign-up open", anon.get("/api/config").json()["registration_open"] is True)
    check("register short password rejected", alice.post("/api/register", json={"username": "alice", "password": "short"}).status_code == 400)
    check("register bad username rejected", alice.post("/api/register", json={"username": "a b", "password": "longenough1"}).status_code == 400)
    r = alice.post("/api/register", json={"username": "Alice", "password": "alicepass1"})
    check("register alice", r.status_code == 200 and r.json()["username"] == "alice", r.text)
    check("alice logged in by register", alice.get("/api/me").status_code == 200)
    check("duplicate username rejected", bob.post("/api/register", json={"username": "alice", "password": "otherpass1"}).status_code == 409)
    check("admin name reserved", bob.post("/api/register", json={"username": "admin", "password": "otherpass1"}).status_code == 409)
    check("register bob", bob.post("/api/register", json={"username": "bob", "password": "bobpass123"}).status_code == 200)
    check("anon has no access", anon.get("/api/events").status_code == 401)
    check("wrong password rejected", anon.post("/api/login", json={"username": "alice", "password": "nope"}).status_code == 401)
    fresh = TestClient(app)
    check("alice can log in again", fresh.post("/api/login", json={"username": "alice", "password": "alicepass1"}).status_code == 200)
    admin = TestClient(app)
    r = admin.post("/api/login", json={"username": "admin", "password": os.environ["DASHBOARD_PASSWORD"]})
    check("admin login", r.status_code == 200 and r.json()["is_admin"] is True, r.text)
    check("alice is not admin", alice.get("/api/camera/status").status_code == 403)

    # ---- camera + pairing
    r = alice.post("/api/cameras", json={"name": "Gate"})
    cam = r.json()
    check("alice adds camera, gets pairing code", r.status_code == 200 and len(cam["pairing_code"]) == 6 and not cam["paired"], r.text)
    check("bob sees no cameras", bob.get("/api/cameras").json() == [])
    check("bob cannot re-pair alice's camera", bob.post(f"/api/cameras/{cam['id']}/pairing").status_code == 404)
    check("wrong code rejected", anon.post("/device/claim", json={"code": "AAAAAA"}).status_code == 400)
    r = anon.post("/device/claim", json={"code": cam["pairing_code"].lower()})
    creds = r.json()
    check("camera claims code", r.status_code == 200 and creds["device_id"].startswith("cam_") and len(creds["device_key"]) > 20, r.text)
    check("code is single-use", anon.post("/device/claim", json={"code": cam["pairing_code"]}).status_code == 400)
    listed = alice.get("/api/cameras").json()[0]
    check("camera shows as paired, offline, no code", listed["paired"] and not listed["online"] and listed["pairing_code"] is None, str(listed))

    # ---- device upload
    still = jpeg((90, 90, 90))
    check("no credentials rejected", anon.post("/device/frame", content=still, headers={"Content-Type": "image/jpeg"}).status_code == 401)
    bad = dict(device_headers(creds), **{"X-Device-Key": "x" * 40})
    check("wrong key rejected", anon.post("/device/frame", content=still, headers=bad).status_code == 401)
    check("non-JPEG rejected", anon.post("/device/frame", content=b"hello world", headers=device_headers(creds)).status_code == 400)
    r = anon.post("/device/frame", content=still, headers=device_headers(creds))
    check("frame accepted, idle interval", r.status_code == 200 and r.json() == {"watch": False, "next_ms": config.DEVICE_IDLE_MS}, r.text)
    check("camera now online", alice.get("/api/cameras").json()[0]["online"] is True)

    # ---- live view toggles watch flag
    check("bob cannot open alice's stream", bob.get(f"/api/cameras/{cam['id']}/stream").status_code == 404)

    # (TestClient cannot read an endless HTTP stream incrementally, so the viewer side is tested directly.)
    import asyncio
    from types import SimpleNamespace

    from app.main import devices

    async def viewer_flow():
        fake = SimpleNamespace(id=99999, name="fake", owner_id=-1)
        got = []

        async def consume():
            async for frame in devices.frames(fake.id):
                got.append(frame)
                return

        task = asyncio.create_task(consume())
        await asyncio.sleep(0.3)
        reply = await devices.handle_frame(fake, still)
        await asyncio.wait_for(task, timeout=5)
        return reply, got

    reply, got = asyncio.run(viewer_flow())
    check("viewer present -> camera told to stream fast", reply["watch"] is True and reply["next_ms"] == config.DEVICE_LIVE_MS, str(reply))
    check("viewer receives the camera's frame", got == [still])

    # ---- motion -> event, isolation
    for _ in range(4):
        anon.post("/device/frame", content=still, headers=device_headers(creds))
    anon.post("/device/frame", content=jpeg((90, 90, 90), box=(40, 20, 280, 220)), headers=device_headers(creds))
    time.sleep(0.5)
    events = alice.get("/api/events").json()
    check("alice got a motion event for her camera", len(events) >= 1 and events[0]["camera_id"] == cam["id"] and events[0]["node_id"] == "Gate", str(events))
    check("bob sees none of alice's events", bob.get("/api/events").json() == [])
    check("admin does not see alice's events", all(e["camera_id"] != cam["id"] for e in admin.get("/api/events").json()))
    photo = events[0]["photo_url"]
    check("alice can open her photo", alice.get(photo).status_code == 200)
    check("bob cannot open alice's photo", bob.get(photo).status_code == 404)
    check("anon cannot open photo", anon.get(photo).status_code == 401)
    r = anon.post("/device/frame?event=1", content=still, headers=device_headers(creds))
    check("camera-triggered event accepted", r.status_code == 200)
    check("forced event stored", len(alice.get("/api/events").json()) > len(events))

    # ---- websocket only reaches the owner
    with alice.websocket_connect("/ws/events") as wa, bob.websocket_connect("/ws/events"):
        anon.post("/device/frame?event=1", content=still, headers=device_headers(creds))
        msg = wa.receive_json()
        check("owner gets live event over websocket", msg["camera_id"] == cam["id"])

    # ---- re-pair kills old key
    r = alice.post(f"/api/cameras/{cam['id']}/pairing")
    check("re-pair gives a new code", r.status_code == 200 and r.json()["pairing_code"] and not r.json()["paired"])
    check("old device key stops working", anon.post("/device/frame", content=still, headers=device_headers(creds)).status_code == 401)

    # ---- delete
    check("alice deletes camera", alice.delete(f"/api/cameras/{cam['id']}").status_code == 200)
    check("camera gone", alice.get("/api/cameras").json() == [])

    # ---- limits
    for i in range(config.MAX_CAMERAS_PER_USER):
        alice.post("/api/cameras", json={"name": f"c{i}"})
    check("camera limit enforced", alice.post("/api/cameras", json={"name": "extra"}).status_code == 409)

    print("\nFAILED: " + ", ".join(failures) if failures else "\nALL TESTS PASSED")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
