import asyncio
import json

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import config
from .camera import CameraHub
from .db import list_events
from .telegram_poller import poll_telegram

app = FastAPI(title="ESP32 Security Dashboard API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[config.CORS_ORIGIN],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/photos", StaticFiles(directory=config.PHOTO_DIR), name="photos")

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
    asyncio.create_task(poll_telegram(_broadcast_event))
    asyncio.create_task(camera.run())


@app.get("/api/events")
def get_events(limit: int = 50):
    return [_serialize_event(e) for e in list_events(limit)]


@app.get("/api/camera/status")
def camera_status():
    return {"connected": camera.connected, "motion_enabled": config.MOTION_ENABLED}


@app.get("/api/stream")
async def proxy_stream():
    """Re-serves the frames of the single shared camera connection (also used for motion detection)."""
    if not config.ESP32_STREAM_URL:
        raise HTTPException(status_code=503, detail="ESP32_STREAM_URL not set")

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
    await websocket.accept()
    connected_sockets.add(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        connected_sockets.discard(websocket)
