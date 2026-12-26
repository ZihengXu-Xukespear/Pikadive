"""Locate bright horizontal cards in a dark scene using JPEG pixels alone."""

from __future__ import annotations

from io import BytesIO

import numpy as np
from PIL import Image, ImageFilter


def _components(mask: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    """Return bounds and area of four-connected regions in a small mask."""
    height, width = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    regions = []
    for y, x in zip(*np.nonzero(mask), strict=True):
        if seen[y, x]:
            continue
        seen[y, x] = True
        stack = [(int(x), int(y))]
        left = right = int(x)
        top = bottom = int(y)
        area = 0
        while stack:
            cx, cy = stack.pop()
            area += 1
            left, right = min(left, cx), max(right, cx)
            top, bottom = min(top, cy), max(bottom, cy)
            for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                if (
                    0 <= nx < width
                    and 0 <= ny < height
                    and mask[ny, nx]
                    and not seen[ny, nx]
                ):
                    seen[ny, nx] = True
                    stack.append((nx, ny))
        regions.append((left, top, right + 1, bottom + 1, area))
    return regions


def _join_bands(regions, width: int, height: int):
    """Join the two visible edges of a card obscured by a horizontal band."""
    bands = [
        r
        for r in regions
        if r[2] - r[0] >= width * 0.10 and r[3] - r[1] >= height * 0.012
    ]
    changed = True
    while changed:
        changed = False
        for i, a in enumerate(bands):
            for j in range(i + 1, len(bands)):
                b = bands[j]
                overlap = min(a[2], b[2]) - max(a[0], b[0])
                gap = max(a[1], b[1]) - min(a[3], b[3])
                if (
                    overlap >= 0.85 * max(a[2] - a[0], b[2] - b[0])
                    and 0 <= gap <= height * 0.08
                    and max(a[3], b[3]) - min(a[1], b[1]) <= height * 0.22
                ):
                    bands[i] = (
                        min(a[0], b[0]),
                        min(a[1], b[1]),
                        max(a[2], b[2]),
                        max(a[3], b[3]),
                        a[4] + b[4],
                    )
                    bands.pop(j)
                    changed = True
                    break
            if changed:
                break
    return bands


def card_centers(jpeg: bytes) -> list[tuple[int, int]]:
    """Return centers of horizontal bright cards, ordered from top to bottom.

    Color is used only to separate bright card edges from the dark background.
    A small closing operation joins gaps caused by text and compression.
    """
    with Image.open(BytesIO(jpeg)) as image:
        width, height = image.size
        if width < 80 or height < 60:
            return []
        sw = min(320, width)
        sh = round(height * sw / width)
        rgb = np.asarray(
            image.convert("RGB").resize((sw, sh), Image.Resampling.BILINEAR),
            dtype=np.int16,
        )
    high, low = rgb.max(axis=2), rgb.min(axis=2)
    bright = (high >= 145) & (((high - low) >= 25) | (low >= 205))
    # Ignore the page chrome and footer in the usual dark scene layout.
    bright[: round(sh * 0.23)] = False
    bright[round(sh * 0.90) :] = False
    binary = Image.fromarray(bright.astype(np.uint8) * 255)
    binary = binary.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3))
    regions = _components(np.asarray(binary) > 0)
    candidates = []
    for x0, y0, x1, y1, area in _join_bands(regions, sw, sh):
        w, h = x1 - x0, y1 - y0
        if not (sw * 0.10 <= w <= sw * 0.40 and sh * 0.05 <= h <= sh * 0.22):
            continue
        if not (1.5 <= w / h <= 4.8 and area >= w * h * 0.24):
            continue
        candidates.append(
            (round((x0 + x1) * width / (2 * sw)), round((y0 + y1) * height / (2 * sh)))
        )
    return sorted(candidates, key=lambda p: (p[1], p[0]))
