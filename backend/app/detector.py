import io
import os
import threading

import httpx
from PIL import Image, ImageDraw

from . import config

# COCO class ids (1-based, as used by this SSD MobileNet model) grouped into what matters for security.
PERSON = {1}
VEHICLE = {2, 3, 4, 6, 8}  # bicycle, car, motorcycle, bus, truck
ANIMAL = {16, 17, 18, 19, 20, 21, 22, 23, 24, 25}  # bird, cat, dog, horse, sheep, cow, elephant, bear, zebra, giraffe
GROUPS = (("person", PERSON), ("vehicle", VEHICLE), ("animal", ANIMAL))
COLOURS = {"person": (255, 64, 64), "vehicle": (255, 200, 0), "animal": (64, 200, 255)}

_session = None
_load_failed = False
_lock = threading.Lock()


def _ensure_model() -> bool:
    if os.path.isfile(config.MODEL_PATH):
        return True
    os.makedirs(os.path.dirname(config.MODEL_PATH), exist_ok=True)
    print(f"Downloading AI model (~29 MB) from {config.MODEL_URL} ...")
    tmp = config.MODEL_PATH + ".part"
    with httpx.stream("GET", config.MODEL_URL, follow_redirects=True, timeout=120) as resp:
        resp.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in resp.iter_bytes():
                f.write(chunk)
    os.replace(tmp, config.MODEL_PATH)
    return True


def _get_session():
    """Loads the model once; returns None (AI off, plain motion alerts) if anything is missing."""
    global _session, _load_failed
    with _lock:
        if _session is None and not _load_failed:
            try:
                import onnxruntime as ort

                _ensure_model()
                _session = ort.InferenceSession(config.MODEL_PATH, providers=["CPUExecutionProvider"])
                print("AI detector ready (person / vehicle / animal).")
            except Exception as exc:
                _load_failed = True
                print(f"AI detector disabled ({exc!r}); alerts will say plain 'Motion'.")
        return _session


def preload() -> None:
    """Loads (and on first run downloads) the model at startup so the first alert isn't delayed."""
    if config.AI_ENABLED:
        _get_session()


def detect(frame: bytes) -> list[dict]:
    """Returns detections [{label, score, box}] with box as (x1, y1, x2, y2) fractions of the image."""
    if not config.AI_ENABLED:
        return []
    session = _get_session()
    if session is None:
        return []
    import numpy as np

    image = Image.open(io.BytesIO(frame)).convert("RGB").resize((300, 300))
    inputs = np.expand_dims(np.asarray(image, dtype=np.uint8), 0)
    boxes, classes, scores, count = session.run(None, {session.get_inputs()[0].name: inputs})
    found = []
    for i in range(int(count[0])):
        if scores[0][i] < config.AI_MIN_SCORE:
            continue
        class_id = int(classes[0][i])
        for label, ids in GROUPS:
            if class_id in ids:
                ymin, xmin, ymax, xmax = (float(v) for v in boxes[0][i])
                found.append({"label": label, "score": float(scores[0][i]), "box": (xmin, ymin, xmax, ymax)})
    return found


def summarize(detections: list[dict]) -> tuple[str, str]:
    """Returns (label, caption). No detection = label 'motion'."""
    if not detections:
        return "motion", "Motion detected (camera)"
    # Most important first: person, then vehicle, then animal.
    order = {name: rank for rank, (name, _) in enumerate(GROUPS)}
    best = min(detections, key=lambda d: (order[d["label"]], -d["score"]))
    counts = {}
    for d in detections:
        counts[d["label"]] = counts.get(d["label"], 0) + 1
    extra = ", ".join(f"{n} {name}" for name, n in counts.items())
    return best["label"], f"{best['label'].capitalize()} detected ({best['score']:.0%}) - {extra}"


def annotate(frame: bytes, detections: list[dict]) -> bytes:
    """Draws a labelled box around each detection on the saved snapshot."""
    if not detections:
        return frame
    image = Image.open(io.BytesIO(frame)).convert("RGB")
    draw = ImageDraw.Draw(image)
    w, h = image.size
    for d in detections:
        x1, y1, x2, y2 = d["box"]
        box = (x1 * w, y1 * h, x2 * w, y2 * h)
        colour = COLOURS[d["label"]]
        draw.rectangle(box, outline=colour, width=3)
        draw.text((box[0] + 4, box[1] + 2), f"{d['label']} {d['score']:.0%}", fill=colour)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=90)
    return out.getvalue()
