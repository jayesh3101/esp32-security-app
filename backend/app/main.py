import asyncio
import json
import os

from fastapi import Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import auth, config
from .camera import CameraHub
from .db import list_events
from .icons import app_icon_png
from .telegram_poller import poll_telegram

app = FastAPI(title="ESP32 Security Dashboard API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[config.CORS_ORIGIN],
    allow_methods=["*"],
    allow_headers=["*"],
)

connected_sockets: set[WebSocket] = set()


def _serialize_event(event) -> dict:
    return {
        "id": event.id,
        "timestamp": event.timestamp.isoformat(),
        "node_id": event.node_id,
        "caption": event.caption,
        "photo_url": f"/photos/{event.photo_filename}" if event.photo_filename else None,
    }


async def _broadcast_event(event) -> None:
    payload = json.dumps(_serialize_event(event))
    for socket in list(connected_sockets):
        try:
            await socket.send_text(payload)
        except Exception:
            connected_sockets.discard(socket)


camera = CameraHub(_broadcast_event)


@app.on_event("startup")
async def start_background_tasks():
    if not config.DASHBOARD_PASSWORD:
        print("WARNING: DASHBOARD_PASSWORD not set - nobody can log in until it is added to .env.")
    asyncio.create_task(poll_telegram(_broadcast_event))
    asyncio.create_task(camera.run())


@app.get("/icon-{size}.png")
def app_icon(size: int):
    # Public on purpose: the browser fetches the manifest and icons before anyone has signed in.
    if size not in (192, 512):
        raise HTTPException(status_code=404)
    return Response(app_icon_png(size), media_type="image/png")


class LoginRequest(BaseModel):
    username: str
    password: str


@app.post("/api/login")
def login(body: LoginRequest, request: Request, response: Response):
    ip = auth.client_ip(request)
    if auth.is_locked_out(ip):
        auth.audit(f"LOGIN_LOCKED ip={ip} user={body.username!r}")
        raise HTTPException(status_code=429, detail="Too many failed attempts, try again later")
    if not auth.check_credentials(body.username, body.password):
        auth.record_failure(ip)
        auth.audit(f"LOGIN_FAILED ip={ip} user={body.username!r}")
        raise HTTPException(status_code=401, detail="Wrong username or password")
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        auth.COOKIE_NAME,
        auth.make_token(body.username),
        max_age=config.SESSION_HOURS * 3600,
        httponly=True,
        samesite="lax",
        secure=secure,
    )
    auth.audit(f"LOGIN_OK ip={ip} user={body.username!r}")
    return {"username": body.username}


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie(auth.COOKIE_NAME)
    return {"ok": True}


@app.get("/api/me")
def me(user: str = Depends(auth.require_user)):
    return {"username": user}


@app.get("/api/events")
def get_events(limit: int = 50, user: str = Depends(auth.require_user)):
    return [_serialize_event(e) for e in list_events(limit)]


@app.get("/api/camera/status")
def camera_status(user: str = Depends(auth.require_user)):
    return {"connected": camera.connected, "motion_enabled": config.MOTION_ENABLED}


@app.get("/photos/{filename}")
def get_photo(filename: str, user: str = Depends(auth.require_user)):
    path = os.path.join(config.PHOTO_DIR, filename)
    if filename != os.path.basename(filename) or not os.path.isfile(path):
        raise HTTPException(status_code=404)
    return FileResponse(path)


@app.get("/api/stream")
async def proxy_stream(request: Request, user: str = Depends(auth.require_user)):
    """Re-serves the frames of the single shared camera connection (also used for motion detection)."""
    if not config.ESP32_STREAM_URL:
        raise HTTPException(status_code=503, detail="ESP32_STREAM_URL not set")
    auth.audit(f"STREAM_VIEW ip={auth.client_ip(request)} user={user!r}")

    async def forward():
        async for frame in camera.frames():
            yield (
                b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                + str(len(frame)).encode()
                + b"\r\n\r\n"
                + frame
                + b"\r\n"
            )

    return StreamingResponse(forward(), media_type="multipart/x-mixed-replace; boundary=frame")


@app.websocket("/ws/events")
async def websocket_events(websocket: WebSocket):
    if not auth.verify_token(websocket.cookies.get(auth.COOKIE_NAME)):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    connected_sockets.add(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        connected_sockets.discard(websocket)


# Serve the built dashboard (npm run build) from the same address, so one process / one URL is enough.
if os.path.isdir(config.FRONTEND_DIST):
    app.mount("/", StaticFiles(directory=config.FRONTEND_DIST, html=True), name="frontend")
