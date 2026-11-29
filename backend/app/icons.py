import io
from functools import lru_cache

from PIL import Image, ImageDraw


@lru_cache(maxsize=None)
def app_icon_png(size: int) -> bytes:
    """Draws the installable-app icon (a camera lens on dark blue) so no binary file has to be shipped."""
    scale = 4  # draw big, shrink for smooth edges
    s = size * scale
    img = Image.new("RGB", (s, s), (15, 23, 42))
    draw = ImageDraw.Draw(img)
    c = s // 2
    for radius_pct, colour in ((0.34, (226, 232, 240)), (0.25, (30, 41, 59)), (0.14, (56, 189, 248))):
        r = int(s * radius_pct)
        draw.ellipse([c - r, c - r, c + r, c + r], fill=colour)
    r = int(s * 0.04)
    cx, cy = c - int(s * 0.06), c - int(s * 0.06)
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 255, 255))
    buf = io.BytesIO()
    img.resize((size, size), Image.LANCZOS).save(buf, "PNG")
    return buf.getvalue()
