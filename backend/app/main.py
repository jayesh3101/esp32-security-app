import asyncio
import json

import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import config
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


@app.on_event("startup")
async def start_poller():
    asyncio.create_task(poll_telegram(_broadcast_event))


@app.get("/api/events")
def get_events(limit: int = 50):
    return [_serialize_event(e) for e in list_events(limit)]


@app.get("/api/stream")
async def proxy_stream():
    """Proxies the ESP32's existing /stream endpoint so the browser never needs the camera's IP."""
    client = httpx.AsyncClient(timeout=None)
    req = client.build_request("GET", config.ESP32_STREAM_URL)
    response = await client.send(req, stream=True)

    async def forward():
        try:
            async for chunk in response.aiter_bytes():
                yield chunk
        finally:
            await response.aclose()
            await client.aclose()

    return StreamingResponse(
        forward(),
        media_type=response.headers.get("content-type", "multipart/x-mixed-replace"),
    )


@app.websocket("/ws/events")
async def websocket_events(websocket: WebSocket):
    await websocket.accept()
    connected_sockets.add(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        connected_sockets.discard(websocket)
