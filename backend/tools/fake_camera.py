"""Pretends to be a camera: pairs with a code, then pushes frames like the real firmware will.

    python tools/fake_camera.py https://your-server CODE      # first run: pairs, saves fake_camera.json
    python tools/fake_camera.py https://your-server           # later runs reuse the saved identity

Every few seconds it sends a plain grey check frame; every ~40 s a bright box appears (fake "intruder").
It speeds up to a few frames per second whenever the server says someone is watching.
"""
import io
import json
import os
import sys
import time

import httpx
from PIL import Image, ImageDraw

STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_camera.json")


def frame(intruder: bool, tick: int) -> bytes:
    img = Image.new("RGB", (320, 240), (80, 90, 100))
    d = ImageDraw.Draw(img)
    d.text((8, 8), time.strftime("%H:%M:%S"), fill=(255, 255, 255))
    if intruder:
        x = 40 + (tick * 20) % 160
        d.rectangle((x, 60, x + 90, 220), fill=(240, 240, 240))
    buf = io.BytesIO()
    img.save(buf, "JPEG")
    return buf.getvalue()


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    server = sys.argv[1].rstrip("/")
    if len(sys.argv) > 2:
        r = httpx.post(f"{server}/device/claim", json={"code": sys.argv[2]}, timeout=20)
        if r.status_code != 200:
            sys.exit(f"Pairing failed: {r.status_code} {r.text}")
        with open(STATE, "w") as f:
            json.dump(r.json(), f)
        print("Paired.", r.json()["device_id"])
    if not os.path.exists(STATE):
        sys.exit("Not paired yet: give the pairing code as the second argument.")
    creds = json.load(open(STATE))
    headers = {"X-Device-Id": creds["device_id"], "X-Device-Key": creds["device_key"], "Content-Type": "image/jpeg"}
    start = time.time()
    n = 0
    with httpx.Client(timeout=20) as client:
        while True:
            n += 1
            intruder = int(time.time() - start) % 40 < 6 and (time.time() - start) > 15
            r = client.post(f"{server}/device/frame", content=frame(intruder, n), headers=headers)
            if r.status_code == 401:
                sys.exit("Server rejected this camera (removed or re-paired). Delete fake_camera.json and pair again.")
            info = r.json()
            print(f"frame {n} sent, watch={info['watch']}, next in {info['next_ms']} ms")
            time.sleep(info["next_ms"] / 1000)


if __name__ == "__main__":
    main()
