# ESP32 Security Dashboard (v1)

Web dashboard that ingests motion alerts from your existing ESP32-CAM + Telegram bot setup and proxies its live MJPEG stream — **no firmware changes required**.

## How it works

- The backend long-polls the same Telegram bot the ESP32 already posts photos+captions to on motion detection. It just reads those messages instead of (or alongside) your phone.
- The backend proxies the ESP32's existing `/stream` endpoint so the dashboard can show live video without the browser needing direct access to the camera's IP.
- The frontend shows the live feed plus a real-time alert feed (pushed over WebSocket as alerts arrive).

## Prerequisites

- Python 3.11+
- Node.js 18+
- Your ESP32-CAM running the existing tutorial firmware, reachable on your network
- Your existing Telegram bot token + chat ID (same ones already in your ESP32 sketch)

## Backend setup

```
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Edit `.env`:
- `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` — same values as in your ESP32 sketch
- `ESP32_STREAM_URL` — the stream URL from the IP your ESP32 prints on boot (e.g. `http://192.168.1.50/stream`)

```
uvicorn app.main:app --reload --port 8000
```

## Frontend setup

```
cd frontend
npm install
npm run dev
```

Open http://localhost:5173

## Notes

- SQLite (`backend/storage/events.db`) stores event history for now; swap for Postgres later if this grows to multiple nodes.
- This is a single-node v1, built against the existing Telegram+stream behavior with zero firmware changes.
- Next phases (require firmware changes): AI classification can actually be added now too (runs on the photos the backend already receives, no firmware needed) — tamper detection, encrypted device comms, and LoRa mesh are the ones that do need firmware/hardware work.
