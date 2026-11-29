import asyncio
import io
import os
import time
import traceback
from datetime import datetime, timezone

import httpx
from PIL import Image, ImageChops, ImageFilter

from . import config, detector, notify
from .db import save_event

SOI = b"\xff\xd8"
EOI = b"\xff\xd9"
ANALYSIS_SIZE = (80, 60)
WARMUP_CHECKS = 8  # ignore the first checks while the camera's auto-exposure settles


class CameraHub:
    """Holds the ONE connection to the ESP32 stream (it serves only one client).

    Every frame is (a) handed to browser viewers via frames() and (b) compared with the
    previous checked frame; enough changed pixels = motion = a saved snapshot + event.
    """

    def __init__(self, on_event):
        self.on_event = on_event
        self.latest: bytes | None = None
        self.seq = 0
        self.connected = False
        self._cond = asyncio.Condition()
        self._prev = None
        self._warmup = 0
        self._last_check = 0.0
        self._last_alert = 0.0
        self._background: set[asyncio.Task] = set()

    async def frames(self):
        """Yields each new JPEG frame; slow viewers simply skip frames."""
        last = self.seq
        while True:
            async with self._cond:
                await self._cond.wait_for(lambda: self.seq != last)
                last = self.seq
                frame = self.latest
            yield frame

    async def run(self) -> None:
        if not config.ESP32_STREAM_URL:
            print("ESP32_STREAM_URL not set, camera/motion detection disabled.")
            return
        await asyncio.to_thread(detector.preload)
        while True:
            try:
                timeout = httpx.Timeout(10, read=15)
                async with httpx.AsyncClient(timeout=timeout) as client:
                    async with client.stream("GET", config.ESP32_STREAM_URL) as resp:
                        resp.raise_for_status()
                        self.connected = True
                        print("Camera stream connected.")
                        buf = b""
                        async for chunk in resp.aiter_bytes():
                            buf += chunk
                            while True:
                                start = buf.find(SOI)
                                if start < 0:
                                    buf = buf[-1:]
                                    break
                                end = buf.find(EOI, start + 2)
                                if end < 0:
                                    buf = buf[start:]
                                    break
                                frame, buf = buf[start : end + 2], buf[end + 2 :]
                                await self._publish(frame)
                            if len(buf) > 2_000_000:
                                buf = b""
            except Exception as exc:
                print(f"Camera stream error: {exc!r}")
            finally:
                self.connected = False
            await asyncio.sleep(3)

    async def _publish(self, frame: bytes) -> None:
        async with self._cond:
            self.latest = frame
            self.seq += 1
            self._cond.notify_all()

        now = time.monotonic()
        if not config.MOTION_ENABLED or now - self._last_check < config.MOTION_CHECK_INTERVAL:
            return
        self._last_check = now
        try:
            moved = await asyncio.to_thread(self._detect, frame)
            if moved and now - self._last_alert >= config.MOTION_COOLDOWN:
                await self._handle_motion(frame, now)
        except Exception:
            traceback.print_exc()

    def _detect(self, frame: bytes) -> bool:
        try:
            img = (
                Image.open(io.BytesIO(frame))
                .convert("L")
                .resize(ANALYSIS_SIZE)
                .filter(ImageFilter.GaussianBlur(1))
            )
        except Exception:
            return False  # truncated/corrupt frame, skip it
        prev, self._prev = self._prev, img
        if prev is None:
            return False
        if self._warmup < WARMUP_CHECKS:
            self._warmup += 1
            return False
        diff = ImageChops.difference(img, prev)
        mask = diff.point(lambda p: 255 if p > config.MOTION_PIXEL_THRESHOLD else 0)
        changed = mask.histogram()[255]
        return changed / (ANALYSIS_SIZE[0] * ANALYSIS_SIZE[1]) >= config.MOTION_MIN_AREA

    async def _handle_motion(self, frame: bytes, now: float) -> None:
        """Motion seen: ask the AI what moved, and only alert for the kinds the user wants."""
        detections = await asyncio.to_thread(detector.detect, frame)
        label, caption = detector.summarize(detections)
        if label not in config.ALERT_ON:
            print(f"Motion ignored ({label}): not in ALERT_ON={sorted(config.ALERT_ON)}")
            return  # e.g. shadows/lighting changes when ALERT_ON excludes plain 'motion'; cooldown not spent
        self._last_alert = now
        photo = await asyncio.to_thread(detector.annotate, frame, detections)
        filename = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')}.jpg"
        with open(os.path.join(config.PHOTO_DIR, filename), "wb") as f:
            f.write(photo)
        event = save_event(caption=caption, photo_filename=filename)
        print(f"{caption}, event {event.id} saved.")
        await self.on_event(event)
        # In the background, so a slow Telegram never stalls the video or the next detection.
        task = asyncio.create_task(notify.send_telegram_photo(caption, photo))
        self._background.add(task)
        task.add_done_callback(self._background.discard)
