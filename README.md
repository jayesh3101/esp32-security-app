# ESP32-CAM Cloud Security

A security camera system where **the camera calls out** to an always-on server, so it works on any
Wi-Fi or phone hotspot and anyone with a login can watch from anywhere.

```
ESP32-CAM (any hotspot) --HTTPS--> server (AI, alerts, storage, login) <--HTTPS-- phone / browser
```

- Camera sends a small check picture every few seconds while nobody watches, and several per second
  while someone has the live view open (the server tells it which).
- The server runs motion detection and an AI classifier (person / vehicle / animal), stores events and
  photos, and sends a Telegram photo alert to the owner of the camera.
- Users sign up, add a camera, and enter the 6-character pairing code on the camera's setup page.
  Each user sees only their own cameras, alerts and photos.

## Repository layout

| Folder | What it is |
|---|---|
| `backend/` | FastAPI server: accounts, camera pairing, device upload API, AI, Telegram, live view |
| `frontend/` | React + Vite dashboard (installable web app), served by the backend |
| `firmware/esp32cam_cloud/` | Arduino sketch for the AI-Thinker ESP32-CAM (setup page, pairing, uploads) |
| `backend/tests/` | End-to-end tests (`test_cloud.py`, `test_telegram.py`) |
| `backend/tools/fake_camera.py` | Pretends to be a camera, for testing the server without hardware |

## Run the backend locally

Needs Python 3.11+ and Node 18+.

```
cd frontend
npm install
npm run build

cd ../backend
python -m venv .venv
.venv\Scripts\activate          # Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env          # Linux: cp .env.example .env
uvicorn app.main:app --port 8000
```

Open http://localhost:8000, create an account, add a camera, and test with:

```
python tools/fake_camera.py http://localhost:8000 PAIRINGCODE
```

### Settings (`backend/.env`)

| Setting | Meaning |
|---|---|
| `SESSION_SECRET` | Long random string that signs login cookies. Set it, or logins reset on restart. |
| `DASHBOARD_USER` / `DASHBOARD_PASSWORD` | Optional built-in admin (for the old single local camera). Leave the password empty to disable. |
| `REGISTRATION_OPEN` | `false` closes public sign-up. |
| `DEVICE_IDLE_MS` / `DEVICE_LIVE_MS` | How often a camera sends a picture when idle / while watched. Idle value drives alert delay and mobile data use. |
| `ALERT_ON` | Which detections raise an alert, e.g. `person,vehicle,animal` (add `motion` for unnamed movement). |
| `TELEGRAM_BOT_TOKEN` | Bot token for per-user alerts. **Keep it only in `.env`.** |
| `LEGACY_TELEGRAM_POLLER` | `false` on the cloud server (users link their own chat); `true` keeps the old single-user mode. |

Only **one** program may read a Telegram bot at a time (a second one gets error 409).

## Deploy on a Linux server (what runs today)

1. Ubuntu 22.04 VM with ports 80 and 443 open (cloud firewall **and** the machine's own iptables).
2. Add swap if memory is small (1 GB machines need it for the AI model).
3. Copy `backend/` and `frontend/dist/` to `~/app`, create a venv, `pip install -r requirements.txt`.
4. Run uvicorn as a systemd service on `127.0.0.1:8000`.
5. Put Caddy in front for automatic HTTPS:

```
your-name.duckdns.org {
    reverse_proxy 127.0.0.1:8000
}
```

## Camera firmware

See `firmware/esp32cam_cloud/esp32cam_cloud.ino`. Arduino IDE settings: board **AI Thinker ESP32-CAM**,
partition **Huge APP**, esp32 board package **2.0.17** (a path with a space in the Windows user name can
break newer packages). Set `DEFAULT_SERVER` to your server's host name.

First start: the camera opens the Wi-Fi **ESP32CAM-Setup**; join it, open `http://192.168.4.1`, pick the
hotspot, type its password and the pairing code from the app. It remembers three networks.
Power it from a proper 5 V supply (USB charger or power bank): weak batteries make the live view fail.

## Security notes

- Login cookies are signed, HttpOnly; failed logins are rate-limited; passwords use scrypt.
- Camera credentials are a per-device key (stored hashed); re-pairing or removing a camera revokes it.
- Photos are only served to the user who owns the camera.
- **Demo shortcut:** the camera does not verify the server's TLS certificate (`tls.setInsecure()`).
  For a real deployment, embed the CA certificate and use `setCACert()`.
- A public cloud server is suitable for a demo; a defence deployment should run on the customer's network.

## Tests

```
cd backend
python tests/test_cloud.py       # accounts, pairing, uploads, isolation (use a throw-away copy of backend/)
python tests/test_telegram.py    # per-user Telegram linking and alerts, with a fake Telegram
```

The tests write to `backend/storage/events.db`, so run them in a copy of the folder.
