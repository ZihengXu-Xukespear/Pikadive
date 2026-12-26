"""Cell address to pointer coordinates using visible spreadsheet grid lines."""

from __future__ import annotations

import io
import itertools
import re

import numpy as np
from PIL import Image


def borders(values):
    peaks = []
    for x in np.argsort(-values):
        if values[x] < 8:
            break
        if all(abs(x - y) > 10 for y in peaks):
            peaks.append(int(x))
    return sorted(peaks)


def locate(sheet: bytes):
    image = np.array(Image.open(io.BytesIO(sheet)).convert("L"), dtype=float)
    h, w = image.shape
    # Find the regular horizontal rules in the otherwise empty side of the table.
    ys = borders(
        np.abs(np.diff(image[:, int(w * 0.81) : int(w * 0.91)], axis=0)).mean(axis=1)
    )
    rows = []
    for a, b in itertools.pairwise(ys):
        gap = b - a
        if not 0.042 * h <= gap <= 0.09 * h:
            continue
        group = [a, b]
        for y in ys:
            if abs(y - group[-1] - gap) < 5:
                group.append(y)
        if len(group) > len(rows):
            rows = group
    if len(rows) < 5:
        return [], []
    strip = image[rows[-3] + 3 : rows[-1] - 3, :]
    xs = borders(np.abs(np.diff(strip, axis=1)).mean(axis=0))
    # A run of wide cells preceded by the narrower row-number gutter.
    cols = []
    for idx, x in enumerate(xs):
        if x < 0.34 * w:
            continue
        run = [x]
        for z in xs[idx + 1 :]:
            if z - run[-1] < w * 0.06:
                continue
            if z - run[-1] > w * 0.16:
                break
            run.append(z)
        if len(run) > len(cols) or (
            len(run) == len(cols) and len(run) >= 5 and x < 0.45 * w
        ):
            cols = run
    if len(cols) < 5:
        return [], []
    return [(a + b) // 2 for a, b in itertools.pairwise(cols)], [
        (a + b) // 2 for a, b in itertools.pairwise(rows)
    ]


def cell_commands(raw, jpeg):
    match = re.fullmatch(
        r"(?i)(?:(?:fill|cell|write)\s+)?([a-z])([1-9][0-9]?)\s+([0-9]{1,9})[.]?",
        raw.strip(),
    )
    if not match:
        return []
    col, row, value = match.groups()
    xs, ys = locate(jpeg)
    i, j = ord(col.upper()) - 65, int(row) - 1
    if not (0 <= i < len(xs) and 0 <= j < len(ys)):
        return []
    return [f"click {xs[i]} {ys[j]}", "type " + value, "press enter"]
