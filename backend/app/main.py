import asyncio
import json
import os
import re

from fastapi import Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import auth, config, db, telegram_link
from .camera import CameraHub
from .devices import DeviceHub, looks_like_jpeg
from .icons import app_icon_png
from .telegram_poller import poll_telegram

app = FastAPI(title="ESP32 Security Dashboard API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[config.CORS_ORIGIN],
    allow_methods=["*"],
    allow_headers=["*"],
)

connected_sockets: dict[WebSocket, auth.Principal] = {}
USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,32}$")


def _serialize_event(event) -> dict:
    return {
        "id": event.id,
        "timestamp": event.timestamp.isoformat(),
        "node_id": event.node_id,
        "camera_id": event.camera_id,
        "caption": event.caption,
        "photo_url": f"/photos/{event.photo_filename}" if event.photo_filename else None,
    }


async def _broadcast_event(event) -> None:
    """Pushes the event only to dashboards that belong to the camera's owner."""
    payload = json.dumps(_serialize_event(event))
    for socket, principal in list(connected_sockets.items()):
        if not db.can_see(principal.id, event.owner_id):
            continue
        try:
            await socket.send_text(payload)
        except Exception:
            connected_sockets.pop(socket, None)


camera = CameraHub(_broadcast_event)  # the old single local camera (admin only)
devices = DeviceHub(_broadcast_event)  # cloud cameras that push frames to us


@app.on_event("startup")
async def start_background_tasks():
    if not config.DASHBOARD_PASSWORD:
        print("NOTE: DASHBOARD_PASSWORD not set - the built-in admin login is off (registered users still work).")
    if config.LEGACY_TELEGRAM_POLLER:
        asyncio.create_task(poll_telegram(_broadcast_event))  # old single-camera setup
    else:
        asyncio.create_task(telegram_link.poll_link_updates())  # cloud: users link their own chat
    asyncio.create_task(camera.run())


@app.get("/icon-{size}.png")
def app_icon(size: int):
    # Public on purpose: the browser fetches the manifest and icons before anyone has signed in.
    if size not in (192, 512):
        raise HTTPException(status_code=404)
    return Response(app_icon_png(size), media_type="image/png")


# ---- accounts -----------------------------------------------------------------------------------

class LoginRequest(BaseModel):
    username: str
    password: str


def _start_session(request: Request, response: Response, principal: auth.Principal) -> None:
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        auth.COOKIE_NAME,
        auth.make_token(principal.username),
        max_age=config.SESSION_HOURS * 3600,
        httponly=True,
        samesite="lax",
        secure=secure,
    )


def _me(principal: auth.Principal) -> dict:
    return {"username": principal.username, "is_admin": principal.is_admin}


@app.get("/api/config")
def public_config():
    # Public: the sign-in page needs to know whether to offer "Create account".
    return {"registration_open": config.REGISTRATION_OPEN}


@app.post("/api/register")
def register(body: LoginRequest, request: Request, response: Response):
    ip = auth.client_ip(request)
    if not config.REGISTRATION_OPEN:
        raise HTTPException(status_code=403, detail="Sign-up is closed")
    if auth.signup_limited(ip):
        auth.audit(f"REGISTER_LIMITED ip={ip}")
        raise HTTPException(status_code=429, detail="Too many sign-ups from this address, try later")
    username = body.username.strip().lower()
    if not USERNAME_RE.match(username):
        raise HTTPException(status_code=400, detail="Username: 3-32 characters, letters, digits . _ -")
    if len(body.password) < 8 or len(body.password) > 200:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    if username == config.DASHBOARD_USER.strip().lower() or db.count_users() >= config.MAX_USERS:
        raise HTTPException(status_code=409, detail="That username is not available")
    user = db.create_user(username, body.password)
    if not user:
        raise HTTPException(status_code=409, detail="That username is not available")
    auth.record_signup(ip)
    auth.audit(f"REGISTER_OK ip={ip} user={username!r}")
    principal = auth.Principal(user.id, user.username, False)
    _start_session(request, response, principal)
    return _me(principal)


@app.post("/api/login")
def login(body: LoginRequest, request: Request, response: Response):
    ip = auth.client_ip(request)
    if auth.is_locked_out(ip):
        auth.audit(f"LOGIN_LOCKED ip={ip} user={body.username!r}")
        raise HTTPException(status_code=429, detail="Too many failed attempts, try again later")
    principal = auth.check_credentials(body.username, body.password)
    if not principal:
        auth.record_failure(ip)
        auth.audit(f"LOGIN_FAILED ip={ip} user={body.username!r}")
        raise HTTPException(status_code=401, detail="Wrong username or password")
    _start_session(request, response, principal)
    auth.audit(f"LOGIN_OK ip={ip} user={principal.username!r}")
    return _me(principal)


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie(auth.COOKIE_NAME)
    return {"ok": True}


@app.get("/api/me")
def me(user: auth.Principal = Depends(auth.require_user)):
    return _me(user)


# ---- cameras (owner side) -----------------------------------------------------------------------

class CameraRequest(BaseModel):
    name: str


def _serialize_camera(cam) -> dict:
    return {
        "id": cam.id,
        "name": cam.name,
        "paired": bool(cam.paired),
        "online": devices.is_online(cam),
        "pairing_code": None if cam.paired else cam.pairing_code,
        "last_seen": cam.last_seen.isoformat() if cam.last_seen else None,
    }


@app.get("/api/cameras")
def get_cameras(user: auth.Principal = Depends(auth.require_user)):
    result = [_serialize_camera(c) for c in db.list_cameras(user.id)]
    if user.is_admin and config.ESP32_STREAM_URL:
        # The original camera that the backend itself pulls from over the local network.
        result.insert(0, {"id": "local", "name": "Local camera", "paired": True, "online": camera.connected,
                          "pairing_code": None, "last_seen": None})
    return result


@app.post("/api/cameras")
def add_camera(body: CameraRequest, user: auth.Principal = Depends(auth.require_user)):
    name = body.name.strip()[:40]
    if not name:
        raise HTTPException(status_code=400, detail="Give the camera a name")
    if db.count_cameras(user.id) >= config.MAX_CAMERAS_PER_USER:
        raise HTTPException(status_code=409, detail=f"Limit of {config.MAX_CAMERAS_PER_USER} cameras reached")
    cam = db.create_camera(user.id, name)
    auth.audit(f"CAMERA_ADDED user={user.username!r} camera={cam.id}")
    return _serialize_camera(cam)


@app.post("/api/cameras/{camera_id}/pairing")
def new_pairing_code(camera_id: int, user: auth.Principal = Depends(auth.require_user)):
    """Fresh pairing code. Any camera already paired to this entry is disconnected."""
    cam = db.reset_pairing(camera_id, user.id)
    if not cam:
        raise HTTPException(status_code=404)
    auth.audit(f"CAMERA_REPAIR user={user.username!r} camera={cam.id}")
    return _serialize_camera(cam)


@app.delete("/api/cameras/{camera_id}")
def remove_camera(camera_id: int, user: auth.Principal = Depends(auth.require_user)):
    if not db.delete_camera(camera_id, user.id):
        raise HTTPException(status_code=404)
    devices.forget(camera_id)
    auth.audit(f"CAMERA_REMOVED user={user.username!r} camera={camera_id}")
    return {"ok": True}


@app.get("/api/cameras/{camera_id}/stream")
async def camera_stream(camera_id: int, request: Request, user: auth.Principal = Depends(auth.require_user)):
    cam = db.get_camera(camera_id, user.id)
    if not cam:
        raise HTTPException(status_code=404)
    auth.audit(f"STREAM_VIEW ip={auth.client_ip(request)} user={user.username!r} camera={cam.id}")
    return StreamingResponse(_mjpeg(devices.frames(cam.id)), media_type="multipart/x-mixed-replace; boundary=frame")


def _mjpeg(frames):
    async def forward():
        async for frame in frames:
            yield (
                b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                + str(len(frame)).encode()
                + b"\r\n\r\n"
                + frame
                + b"\r\n"
            )

    return forward()


# ---- cameras (device side: authenticated with the device key, not a login) ----------------------

class ClaimRequest(BaseModel):
    code: str


@app.post("/device/claim")
def device_claim(body: ClaimRequest, request: Request):
    """The camera's setup page sends the pairing code the user typed; we answer with its permanent id + key."""
    ip = auth.client_ip(request)
    if auth.is_locked_out(ip):
        raise HTTPException(status_code=429, detail="Too many attempts, try again later")
    result = db.claim_pairing_code(body.code)
    if not result:
        auth.record_failure(ip)
        auth.audit(f"DEVICE_CLAIM_FAILED ip={ip}")
        raise HTTPException(status_code=400, detail="Invalid or expired pairing code")
    auth.audit(f"DEVICE_CLAIMED ip={ip} device={result[0]}")
    return {"device_id": result[0], "device_key": result[1]}


@app.post("/device/frame")
async def device_frame(request: Request, event: int = 0):
    """Body = one JPEG. event=1 means the camera itself saw something (e.g. its PIR sensor).

    The reply tells the camera whether someone is watching and how long to wait before the next frame.
    """
    cam = db.authenticate_device(request.headers.get("x-device-id"), request.headers.get("x-device-key"))
    if not cam:
        raise HTTPException(status_code=401, detail="Unknown device")
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > config.DEVICE_MAX_FRAME_BYTES:
        raise HTTPException(status_code=413, detail="Frame too large")
    frame = await request.body()
    if len(frame) > config.DEVICE_MAX_FRAME_BYTES:
        raise HTTPException(status_code=413, detail="Frame too large")
    if not looks_like_jpeg(frame):
        raise HTTPException(status_code=400, detail="Body must be a JPEG")
    return await devices.handle_frame(cam, frame, forced=bool(event))


# ---- Telegram alerts (per user) ----------------------------------------------------------------

@app.get("/api/telegram")
def telegram_status(user: auth.Principal = Depends(auth.require_user)):
    available = telegram_link.available() and not user.is_admin
    return {"available": available, "linked": bool(available and db.get_telegram_chat(user.id))}


@app.post("/api/telegram/link")
def telegram_start_link(user: auth.Principal = Depends(auth.require_user)):
    if user.is_admin or not telegram_link.available():
        raise HTTPException(status_code=503, detail="Telegram alerts are not available")
    return {"url": telegram_link.make_link(user.id)}


@app.delete("/api/telegram")
def telegram_unlink(user: auth.Principal = Depends(auth.require_user)):
    if not user.is_admin:
        db.set_telegram_chat(user.id, None)
    return {"ok": True}


# ---- events / photos ----------------------------------------------------------------------------

@app.get("/api/events")
def get_events(limit: int = 50, user: auth.Principal = Depends(auth.require_user)):
    return [_serialize_event(e) for e in db.list_events(user.id, min(max(limit, 1), 200))]


@app.get("/api/camera/status")
def camera_status(user: auth.Principal = Depends(auth.require_admin)):
    return {"connected": camera.connected, "motion_enabled": config.MOTION_ENABLED}


@app.get("/photos/{filename}")
def get_photo(filename: str, user: auth.Principal = Depends(auth.require_user)):
    path = os.path.join(config.PHOTO_DIR, filename)
    if filename != os.path.basename(filename) or not os.path.isfile(path):
        raise HTTPException(status_code=404)
    event = db.event_for_photo(filename)
    if not event or not db.can_see(user.id, event.owner_id):
        raise HTTPException(status_code=404)  # 404, not 403: don't reveal that other users' photos exist
    return FileResponse(path)


@app.get("/api/stream")
async def proxy_stream(request: Request, user: auth.Principal = Depends(auth.require_admin)):
    """Re-serves the frames of the single shared local camera connection (also used for motion detection)."""
    if not config.ESP32_STREAM_URL:
        raise HTTPException(status_code=503, detail="ESP32_STREAM_URL not set")
    auth.audit(f"STREAM_VIEW ip={auth.client_ip(request)} user={user.username!r}")
    return StreamingResponse(_mjpeg(camera.frames()), media_type="multipart/x-mixed-replace; boundary=frame")


@app.websocket("/ws/events")
async def websocket_events(websocket: WebSocket):
    principal = auth.principal_for(auth.verify_token(websocket.cookies.get(auth.COOKIE_NAME)))
    if not principal:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    connected_sockets[websocket] = principal
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        connected_sockets.pop(websocket, None)


# Serve the built dashboard (npm run build) from the same address, so one process / one URL is enough.
if os.path.isdir(config.FRONTEND_DIST):
    app.mount("/", StaticFiles(directory=config.FRONTEND_DIST, html=True), name="frontend")
