"""Find saturated circular objects in a JPEG screen frame.

The result contains only image measurements, in pixel coordinates. The
detector does not inspect application state or rank objects by relevance.
Requires NumPy and Pillow.
"""

from __future__ import annotations

import io
import math
from itertools import pairwise

import numpy as np
from PIL import Image

COLORS = ("red", "orange", "yellow", "green", "cyan", "blue", "purple", "pink")


def _color_map(rgb: np.ndarray) -> np.ndarray:
    """Return zero for low saturation pixels and a hue class otherwise."""
    rgb = rgb.astype(np.float32) / 255.0
    r, g, b = np.moveaxis(rgb, -1, 0)
    high = rgb.max(axis=2)
    low = rgb.min(axis=2)
    delta = high - low
    safe = np.where(delta > 0, delta, 1)
    hue = np.zeros_like(high)
    is_red = high == r
    is_green = (high == g) & ~is_red
    is_blue = ~(is_red | is_green)
    hue[is_red] = ((g - b) / safe)[is_red] % 6
    hue[is_green] = ((b - r) / safe + 2)[is_green]
    hue[is_blue] = ((r - g) / safe + 4)[is_blue]
    hue *= 60
    labels = np.zeros(high.shape, dtype=np.uint8)
    labels[(hue < 15) | (hue >= 345)] = 1
    labels[(hue >= 15) & (hue < 38)] = 2
    labels[(hue >= 38) & (hue < 68)] = 3
    labels[(hue >= 68) & (hue < 165)] = 4
    labels[(hue >= 165) & (hue < 185)] = 5
    labels[(hue >= 185) & (hue < 255)] = 6
    labels[(hue >= 255) & (hue < 300)] = 7
    labels[(hue >= 300) & (hue < 345)] = 8
    labels[(high < 0.65) | (delta < 0.50 * high)] = 0
    return labels


def circles(jpeg: bytes) -> list[tuple[int, int, int, str]]:
    """Return (center x, center y, radius, color) in screen order."""
    with Image.open(io.BytesIO(jpeg)) as image:
        rgb = np.asarray(image.convert("RGB"))
        labels = _color_map(rgb)
    height, width = labels.shape
    # Connect adjacent runs of the same hue. A run is one contiguous interval
    # in a row, which avoids a Python loop over every image pixel.
    parents: list[int] = []
    runs: list[tuple[int, int, int, int]] = []

    def root(i: int) -> int:
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    previous: list[tuple[int, int, int, int]] = []
    for y, row in enumerate(labels):
        edges = np.flatnonzero(np.diff(np.pad(row, (1, 1))))
        current = []
        for left, right in pairwise(edges):
            color = int(row[left])
            if not color:
                continue
            # right is exclusive
            i = len(parents)
            parents.append(i)
            runs.append((int(left), int(right), y, color))
            for a, b, c, j in previous:
                if c == color and a <= right and b >= left:
                    parents[root(j)] = root(i)
            current.append((int(left), int(right), color, i))
        previous = current

    # Component bounds and pixel counts support a simple shape test.
    components: dict[int, list[int]] = {}
    for i, (left, right, y, color) in enumerate(runs):
        key = root(i)
        if key not in components:
            components[key] = [left, y, right, y + 1, right - left, color]
        else:
            box = components[key]
            box[0] = min(box[0], left)
            box[1] = min(box[1], y)
            box[2] = max(box[2], right)
            box[3] = max(box[3], y + 1)
            box[4] += right - left

    candidates = {}
    for key, (left, top, right, bottom, area, color) in components.items():
        w, h = right - left, bottom - top
        radius = (w + h) / 4
        if not (7 <= radius <= 0.10 * min(width, height)):
            continue
        if not 0.78 <= w / h <= 1.28:
            continue
        # Filled disks and disks with a bright central highlight both qualify.
        if not 0.34 <= area / (w * h) <= 0.93:
            continue
        candidates[key] = (left, top, right, bottom, color)

    # Compare the outer edge of each row with a circle. This rejects broad
    # beams and other shapes that happen to have nearly square bounds.
    outlines: dict[int, dict[int, tuple[int, int]]] = {key: {} for key in candidates}
    for i, (left, right, y, _) in enumerate(runs):
        key = root(i)
        if key not in outlines:
            continue
        old = outlines[key].get(y, (left, right))
        outlines[key][y] = (min(old[0], left), max(old[1], right))
    found = []
    for key, (left, top, right, bottom, color) in candidates.items():
        w, h = right - left, bottom - top
        center_x = (left + right) / 2
        center_y = (top + bottom) / 2
        error = 0.0
        for y in range(top, bottom):
            t = (y + 0.5 - center_y) / (h / 2)
            half = w / 2 * math.sqrt(max(0.0, 1 - t * t))
            a, b = outlines[key].get(y, (center_x, center_x))
            error += (abs(a - (center_x - half)) + abs(b - (center_x + half))) / (2 * w)
        if error / h > 0.16:
            continue
        # A disk has a visible edge. A beam can have circular bounds while
        # its saturation threshold falls on a smooth color gradient.
        angles = np.arange(32) * (2 * np.pi / 32)
        dx, dy = np.cos(angles), np.sin(angles)

        samples = []
        for offset in (-2, 3):
            xs = np.clip(
                np.rint(center_x + (w / 2 + offset) * dx), 0, width - 1
            ).astype(int)
            ys = np.clip(
                np.rint(center_y + (h / 2 + offset) * dy), 0, height - 1
            ).astype(int)
            samples.append(rgb[ys, xs].astype(float))
        contrast = np.linalg.norm(samples[0] - samples[1], axis=1) / math.sqrt(3)
        if np.median(contrast) < 25:
            continue
        found.append(
            (
                round((left + right - 1) / 2),
                round((top + bottom - 1) / 2),
                round((w + h) / 4),
                COLORS[color - 1],
            )
        )
    # A highlight can split a disk into a large ring and a tiny inner region.
    # Keep one measurement when one component is contained in another.
    outer: list[tuple[int, int, int, str]] = []
    for x, y, radius, color in sorted(found, key=lambda item: -item[2]):
        if any((x - a) ** 2 + (y - b) ** 2 < (r - radius) ** 2 for a, b, r, _ in outer):
            continue
        outer.append((x, y, radius, color))
    return sorted(outer, key=lambda item: (item[1], item[0]))
