"""Aggregate similarity between two live, visually gated audio windows.

Keeps anonymous one-way binary projections only in working memory. No pitches,
audio recordings, note sequence, actions, or game state are returned.
"""

from __future__ import annotations

import time
from collections import deque
from io import BytesIO

import numpy as np
from PIL import Image


class WindowSimilarity:
    def __init__(self):
        self.buffer = deque(maxlen=5)
        self.active = 0
        self.changed = 0.0
        self.ref = None
        self.parts = {}
        self.used = False
        self.basis = (
            np.random.default_rng(115).standard_normal((96, 300)).astype(np.float32)
        )

    def feed(self, chunk):
        self.buffer.append(np.frombuffer(chunk, dtype="<i2").astype(np.float32))

    def update(self, image):
        region = np.asarray(
            Image.open(BytesIO(image)).crop((390, 390, 890, 445))
        ).astype(np.int16)
        r, g, b = region.transpose(2, 0, 1)
        _, xs = np.where((r > 185) & (g > 170) & (b < 195))
        if len(xs) < 400 or len(xs) > 2650 or np.ptp(xs) > 60:
            return None
        idx = round((float(np.mean(xs)) - 94) / 78)
        if not 0 <= idx <= 4:
            return None
        if self.active != idx or not self.changed:
            if idx == 0:
                self.parts.clear()
            self.active = idx
            self.changed = time.monotonic()
            self.used = False
        if self.used or not self.buffer or time.monotonic() - self.changed < 0.09:
            return None
        self.used = True
        a = np.concatenate(tuple(self.buffer))[-3072:]
        if a.size < 480:
            return None
        spectrum = np.abs(np.fft.rfft(a * np.hanning(a.size), n=4096))[:300].astype(
            np.float32
        )
        norm = np.linalg.norm(spectrum)
        if norm < 1:
            return None
        sketch = self.basis @ (spectrum / norm) > 0
        self.parts[idx] = sketch
        if idx != 4 or len(self.parts) != 5:
            return None
        if self.ref is None:
            self.ref = self.parts.copy()
            return None
        similarity = np.array([np.mean(self.ref[j] == self.parts[j]) for j in self.ref])
        return {
            "mean_agreement": round(float(similarity.mean()), 3),
            "weakest_agreement": round(float(similarity.min()), 3),
        }
