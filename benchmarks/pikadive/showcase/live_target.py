"""Single-frame visual attention on a falling target. No sound or key mapping."""

from __future__ import annotations

import io
import time

import numpy as np
from PIL import Image


class TargetView:
    def __init__(self):
        self.last = 0.0
        self.down = False
        self.playing = False
        self.anchor = None
        self.changed = 0.0

    def sample(self, jpeg):
        im = Image.open(io.BytesIO(jpeg)).convert("RGB")
        pixels = np.array(im, dtype=np.int16)
        # Check only the current active strip and the player-control labels.
        if np.mean(pixels[720:750, 230:1050, 0] > 135) < 0.5:
            self.playing = False
            return None
        self.playing = True
        r, g, b = pixels[450:585, 214:1066].transpose(2, 0, 1)
        ys, xs = np.where(
            (b > 194) & (g > 186) & (r > 100) & (b - r > 35) & (g - r > 20)
        )
        if len(xs) < 85:
            return None
        low = ys.max()
        if low < 101 or low > 134:
            return None
        loc = xs[ys > low - 10]
        if len(loc) < 28:
            return None
        x = int(np.median(loc)) + 214
        now = time.monotonic()
        if now - self.last < 0.49:
            return None
        if self.anchor == x and now - self.last < 0.56:
            return None
        self.anchor = x
        self.last = now
        # Preserve the visible glyph for the model, without reading names.
        view = im.crop((x - 39, 700, x + 39, 770)).resize((234, 210))
        buf = io.BytesIO()
        view.save(buf, format="JPEG", quality=95)
        return buf.getvalue()
