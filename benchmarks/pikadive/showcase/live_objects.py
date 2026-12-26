"""Pixel-only candidates from the Arena's right-hand top-view panel.

Coordinates are in the original JPEG's pixels. No game data is accessed.
"""

from __future__ import annotations

from io import BytesIO

import numpy as np
from PIL import Image, ImageFilter


def _components(mask: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    """Return bounding boxes and areas of eight-connected mask components."""
    pixels = set(zip(*np.nonzero(mask)))
    found = []
    while pixels:
        y, x = pixels.pop()
        stack = [(y, x)]
        left = right = x
        top = bottom = y
        area = 0
        while stack:
            y, x = stack.pop()
            area += 1
            left, right = min(left, x), max(right, x)
            top, bottom = min(top, y), max(bottom, y)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    neighbor = (y + dy, x + dx)
                    if neighbor in pixels:
                        pixels.remove(neighbor)
                        stack.append(neighbor)
        found.append((int(left), int(top), int(right), int(bottom), area))
    return found


def _clean(mask: np.ndarray) -> np.ndarray:
    image = Image.fromarray(mask.astype(np.uint8) * 255)
    return (
        np.asarray(
            image.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3))
        )
        > 0
    )


def objects(jpeg: bytes) -> dict:
    """Return objects, crosshairs and containers as pixel-coordinate candidates.

    Each candidate has `center` and `bbox` (inclusive xyxy). Colored objects
    also have `color`. Container centers are ordered from left to right.
    """
    with Image.open(BytesIO(jpeg)) as image:
        rgb = np.asarray(image.convert("RGB"), dtype=np.int16)
    height, width = rgb.shape[:2]
    # The top-view *panel* is part of the responsive screen layout. Detection
    # inside it is based on image components, with no assumed object positions.
    x0, x1 = round(width * 0.711), round(width * 0.977)
    y0, y1 = round(height * 0.429), round(height * 0.733)
    panel = rgb[y0:y1, x0:x1]
    r, g, b = np.moveaxis(panel, -1, 0)
    scale = width / 1280

    def item(box: tuple[int, int, int, int, int]) -> dict:
        l, t, rr, bb, _ = box
        return {
            "center": [round(x0 + (l + rr) / 2), round(y0 + (t + bb) / 2)],
            "bbox": [x0 + l, y0 + t, x0 + rr, y0 + bb],
        }

    def size_ok(box: tuple[int, int, int, int, int], lo: float, hi: float) -> bool:
        l, t, rr, bb, _ = box
        w, h = (rr - l + 1) / scale, (bb - t + 1) / scale
        return lo <= w <= hi and lo <= h <= hi and 0.45 <= w / h <= 2.2

    color_masks = {
        "red": (r > 145) & (r > g * 1.5) & (r > b * 1.4),
        "blue": (b > 120) & (b > r * 1.5) & (b > g * 1.2),
        "green": (g > 105) & (g > r * 1.25) & (g > b * 1.2),
        "yellow": (r > 155) & (g > 110) & (r > b * 1.55) & (g > b * 1.3),
    }
    # Locate the belt by its long, dark horizontal surface. This excludes
    # similarly colored parts of the arm from the small-object candidates.
    belt_boxes = [
        box
        for box in _components(_clean(panel.max(axis=2) < 110))
        if (box[2] - box[0]) >= 110 * scale
        and (box[3] - box[1]) >= 8 * scale
        and (box[2] - box[0]) >= 3 * (box[3] - box[1])
    ]
    belt = max(belt_boxes, key=lambda box: box[4]) if belt_boxes else None
    candidates = []
    for color, mask in color_masks.items():
        for box in _components(_clean(mask)):
            l, t, rr, bb, area = box
            cx, cy = (l + rr) / 2, (t + bb) / 2
            on_belt = belt is not None and (
                belt[0] <= cx <= belt[2] and belt[1] <= cy <= belt[3]
            )
            if on_belt and size_ok(box, 5, 22) and area >= 16 * scale**2:
                candidates.append({**item(box), "color": color})

    cyan = (r < 155) & (g > 130) & (b > 140) & (g > r + 35) & (b > r + 40)
    # Group disconnected strokes of a crosshair before measuring its center.
    expanded = (
        np.asarray(
            Image.fromarray(cyan.astype(np.uint8) * 255).filter(
                ImageFilter.MaxFilter(7)
            )
        )
        > 0
    )
    crosshairs = []
    for l, t, rr, bb, _ in _components(expanded):
        ys, xs = np.nonzero(cyan[t : bb + 1, l : rr + 1])
        if not len(xs):
            continue
        box = (
            l + int(xs.min()),
            t + int(ys.min()),
            l + int(xs.max()),
            t + int(ys.max()),
            len(xs),
        )
        if size_ok(box, 5, 35) and box[4] >= 10 * scale**2:
            crosshairs.append(item(box))

    # Empty bins have faint tinted, near-rectangular surfaces. Find them
    # independently of their labels and retain a geometrically aligned trio.
    smooth = np.asarray(
        Image.fromarray(panel.astype(np.uint8)).filter(ImageFilter.GaussianBlur(2)),
        dtype=np.float64,
    )
    chroma = smooth - smooth.mean(axis=2, keepdims=True)
    pale = smooth.min(axis=2) >= 195
    background = np.median(chroma[pale], axis=0) if pale.any() else np.zeros(3)
    tint = pale & (np.max(np.abs(chroma - background), axis=2) > 2.8)
    boxes = [
        box
        for box in _components(_clean(tint))
        if size_ok(box, 27, 65) and box[4] >= 350 * scale**2
    ]
    from itertools import combinations

    triples = []
    for triple in combinations(boxes, 3):
        ordered = sorted(triple, key=lambda v: v[0])
        centers = [((v[0] + v[2]) / 2, (v[1] + v[3]) / 2) for v in ordered]
        dx = [centers[i + 1][0] - centers[i][0] for i in range(2)]
        dy = max(c[1] for c in centers) - min(c[1] for c in centers)
        if min(dx) >= 28 * scale and max(dx) <= 75 * scale and dy <= 10 * scale:
            triples.append((abs(dx[0] - dx[1]) + dy, ordered))
    bins = min(triples, key=lambda v: v[0])[1] if triples else []
    return {
        "objects": sorted(candidates, key=lambda v: v["center"][0]),
        "crosshairs": crosshairs,
        "containers": [item(box) for box in bins],
    }
