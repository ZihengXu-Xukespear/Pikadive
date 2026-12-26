"""Pin the last screen visible at voice onset for a later visual comparison.

This module has no input executor, game state or recognition templates.
"""

from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageDraw


class OnsetMemory:
    def __init__(self):
        self.latest = None
        self.pinned = None
        self.last_active = -10.0
        self.last_pin = -10.0

    def feed(self, chunk, t):
        if not len(chunk):
            return False
        power = float(
            np.mean(np.square(np.frombuffer(chunk, dtype="<i2").astype(float)))
        )
        if power < 450**2:
            return False
        gap = t - self.last_active
        self.last_active = t
        if self.latest is None or gap < 1.0 or t - self.last_pin < 2.0:
            return False
        self.pinned = self.latest
        self.last_pin = t
        return True

    def view(self, frame):
        self.latest = frame
        if self.pinned is None:
            return frame
        img = Image.open(io.BytesIO(frame)).convert("RGB")
        w, h = img.size
        memory = Image.open(io.BytesIO(self.pinned))
        # Enlarge only the center of the spoken snapshot. Keep pointer coordinates unchanged.
        crop = memory.crop((w // 4, h // 4, w * 3 // 4, h * 5 // 6))
        crop.thumbnail((310, 213))
        x = w - crop.width - 14
        y = h - crop.height - 10
        draw = ImageDraw.Draw(img)
        draw.rectangle((x - 3, y - 23, w, h), fill=(0, 28, 40))
        draw.text(
            (x, y - 20), "MEMORY AT VOICE ONSET - REFERENCE ONLY", fill=(255, 233, 80)
        )
        img.paste(crop, (x, y))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=88)
        return buf.getvalue()
