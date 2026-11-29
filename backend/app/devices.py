"""Cloud cameras: each camera pushes JPEG frames to us (it never has to be reachable from outside).

Per camera we keep (a) the latest frame, so signed-in owners can watch live, and (b) a small
motion-detection state. A camera sends a check frame every few seconds while nobody watches and
several per second while someone does ("watch" flag in our reply), which keeps mobile data low.
"""
import asyncio
import io
import os
import time
import traceback
from datetime import datetime, timezone

from PIL import Image, ImageChops, ImageFilter

from . import config, db, detector, telegram_link

ANALYSIS_SIZE = (80, 60)
WARMUP_CHECKS = 2  # check frames are seconds apart, so a short warm-up is enough
WATCH_HOLD_SECONDS = 20  # keep telling the camera to stream this long after the last viewer ping


def looks_like_jpeg(data: bytes) -> bool:
    return len(data) > 4 and data[:2] == b"\xff\xd8" and data[-2:] == b"\xff\xd9"


class _Motion:
    def __init__(self):
        self.prev = None
        self.warmup = 0
        self.last_alert = 0.0
        self.last_check = 0.0


class _Slot:
    """Everything the server keeps in memory for one camera."""

    def __init__(self):
        self.latest: bytes | None = None
        self.seq = 0
        self.cond = asyncio.Condition()
        self.watch_until = 0.0
        self.motion = _Motion()


class DeviceHub:
    def __init__(self, on_event):
        self.on_event = on_event  # async callable(event) -> pushes it to the owner's open dashboards
        self._slots: dict[int, _Slot] = {}
        self._tasks: set[asyncio.Task] = set()

    def _slot(self, camera_id: int) -> _Slot:
        return self._slots.setdefault(camera_id, _Slot())

    def forget(self, camera_id: int) -> None:
        self._slots.pop(camera_id, None)

    def is_online(self, camera) -> bool:
        if not camera.last_seen:
            return False
        seen = camera.last_seen if camera.last_seen.tzinfo else camera.last_seen.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - seen).total_seconds() < config.DEVICE_ONLINE_SECONDS

    # ---- viewers -------------------------------------------------------------------------------

    def want_watch(self, camera_id: int) -> None:
        self._slot(camera_id).watch_until = time.monotonic() + WATCH_HOLD_SECONDS

    def watching(self, camera_id: int) -> bool:
        return time.monotonic() < self._slot(camera_id).watch_until

    async def frames(self, camera_id: int):
        """Yields each new JPEG for the live view and keeps the camera's 'watch' flag alive meanwhile."""
        slot = self._slot(camera_id)
        last = slot.seq
        while True:
            self.want_watch(camera_id)
            try:
                async with slot.cond:
                    await asyncio.wait_for(slot.cond.wait_for(lambda: slot.seq != last), timeout=5)
                    last = slot.seq
                    frame = slot.latest
            except asyncio.TimeoutError:
                continue  # no frame yet (camera asleep/slow): just refresh the flag and wait again
            yield frame

    # ---- camera side ---------------------------------------------------------------------------

    async def handle_frame(self, camera, frame: bytes, forced: bool = False) -> dict:
        """Called for every upload. forced=True means the camera itself saw something (e.g. its PIR)."""
        db.touch_camera(camera.id)
        slot = self._slot(camera.id)
        async with slot.cond:
            slot.latest = frame
            slot.seq += 1
            slot.cond.notify_all()

        now = time.monotonic()
        m = slot.motion
        if forced or (config.MOTION_ENABLED and now - m.last_check >= config.MOTION_CHECK_INTERVAL):
            m.last_check = now
            try:
                moved = forced or await asyncio.to_thread(self._moved, m, frame)
                if moved and now - m.last_alert >= config.MOTION_COOLDOWN:
                    await self._handle_motion(camera, frame, m, now, forced)
            except Exception:
                traceback.print_exc()

        watch = self.watching(camera.id)
        return {"watch": watch, "next_ms": config.DEVICE_LIVE_MS if watch else config.DEVICE_IDLE_MS}

    @staticmethod
    def _moved(m: _Motion, frame: bytes) -> bool:
        try:
            img = (
                Image.open(io.BytesIO(frame))
                .convert("L")
                .resize(ANALYSIS_SIZE)
                .filter(ImageFilter.GaussianBlur(1))
            )
        except Exception:
            return False
        prev, m.prev = m.prev, img
        if prev is None:
            return False
        if m.warmup < WARMUP_CHECKS:
            m.warmup += 1
            return False
        diff = ImageChops.difference(img, prev)
        mask = diff.point(lambda p: 255 if p > config.MOTION_PIXEL_THRESHOLD else 0)
        return mask.histogram()[255] / (ANALYSIS_SIZE[0] * ANALYSIS_SIZE[1]) >= config.MOTION_MIN_AREA

    async def _handle_motion(self, camera, frame: bytes, m: _Motion, now: float, forced: bool) -> None:
        detections = await asyncio.to_thread(detector.detect, frame)
        label, caption = detector.summarize(detections)
        if label not in config.ALERT_ON and not forced:
            print(f"[{camera.name}] motion ignored ({label}): not in ALERT_ON")
            return
        m.last_alert = now
        photo = await asyncio.to_thread(detector.annotate, frame, detections)
        filename = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')}_c{camera.id}.jpg"
        with open(os.path.join(config.PHOTO_DIR, filename), "wb") as f:
            f.write(photo)
        event = db.save_event(
            caption=caption, photo_filename=filename, node_id=camera.name, camera_id=camera.id, owner_id=camera.owner_id
        )
        print(f"[{camera.name}] {caption}, event {event.id} saved.")
        await self.on_event(event)
        # Telegram in the background, so a slow Telegram never delays the camera's upload reply.
        task = asyncio.create_task(telegram_link.notify_owner(camera.owner_id, f"{caption} - {camera.name}", photo))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
