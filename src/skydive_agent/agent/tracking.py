"""Track an initially marked member of a row of similar moving objects.

Uses only visible pixels. There is no action or click policy here. Track state
belongs to one request and is discarded on loss of evidence, never persisted.
"""

from __future__ import annotations

from dataclasses import dataclass
import io
import math
import re
from statistics import median
from typing import Sequence

import numpy as np
from PIL import Image

from ..types import ScreenFrame


def requests_tracking(text: str) -> bool:
    return bool(
        re.search(
            r"\btrack(?:ing)?\s+(?:this|that|the|a|an)\b[^.!?\n]{0,70}"
            r"\b(?:moving|object|target|marker|highlighted|screen|motion|crossing|visible|icon)\b"
            r"|\b(?:screen|display)\b[\s\S]{0,650}\btrack\s+(?:this|that)\b"
            r"|(?:跟踪|追踪|盯住|看住)[^。！？\n]{0,34}(?:目标|物体|移动|亮起|高亮|屏幕|轨迹|图标|标记|交换)",
            text,
            re.I,
        )
    )


@dataclass(frozen=True)
class Spot:
    x: float
    y: float
    w: int
    h: int
    channel: int


def _components(rgb: np.ndarray) -> list[Spot]:
    """Dominant-colour components, joining horizontal runs on adjacent scan lines."""
    r, g, b = rgb.transpose(2, 0, 1)
    labels = np.zeros(r.shape, dtype=np.int8)
    for idx, (a, c, d) in enumerate(((r, g, b), (g, b, r), (b, r, g)), 1):
        labels[(a > 90) & (a - np.maximum(c, d) > 38)] = idx
    ys, xs = np.nonzero(np.diff(np.pad(labels, ((0, 0), (1, 1))), axis=1))
    if len(xs) > 8000:
        return []
    boxes: list[list[int]] = []
    groups: list[int] = []
    previous: list[tuple[int, int, int, int, int]] = []
    current: list[tuple[int, int, int, int, int]] = []

    def root(i: int) -> int:
        while i != groups[i]:
            i = groups[i]
        return i

    row = -1
    for y, x, end in zip(ys[:-1].tolist(), xs[:-1].tolist(), xs[1:].tolist()):
        if end - x < 3 or x >= labels.shape[1] or not (channel := int(labels[y, x])):
            continue
        if row != y:
            previous, current = (current if y == row + 1 else []), []
            row = y
        links = {
            root(i)
            for left, right, _, col, i in previous
            if col == channel and left < end and right > x
        }
        idx = len(groups)
        if not links:
            groups.append(idx)
            boxes.append([x, y, end, y + 1, channel, end - x])
        else:
            idx = min(links)
            box = boxes[idx]
            box[0], box[2], box[3] = min(x, box[0]), max(end, box[2]), y + 1
            box[5] += end - x
            for other in links - {idx}:
                groups[other] = idx
                old = boxes[other]
                box[0], box[1], box[2] = (
                    min(old[0], box[0]),
                    min(old[1], box[1]),
                    max(old[2], box[2]),
                )
                box[5] += old[5]
        current.append((x, end, y, channel, idx))
    return [
        Spot((l + r) / 2, (u + d) / 2, r - l, d - u, col)
        for i, (l, u, r, d, col, area) in enumerate(boxes)
        if groups[i] == i
        and 7 <= r - l <= 56
        and 6 <= d - u <= 60
        and 0.45 < (r - l) / (d - u) < 2.4
        and area > 0.33 * (r - l) * (d - u)
    ]


def _pixels(jpeg: bytes) -> np.ndarray:
    with Image.open(io.BytesIO(jpeg)) as im:
        im.draft("RGB", (280, 135))
        size = (320, max(1, round(320 * im.height / im.width)))
        return np.asarray(
            im.convert("RGB").resize(size, Image.Resampling.BILINEAR), dtype=np.int16
        )


def _similar(a: Spot, b: Spot) -> bool:
    return (
        a.channel == b.channel and 0.64 < a.w / b.w < 1.42 and 0.63 < a.h / b.h < 1.42
    )


def _marker(rgb: np.ndarray, obj: Spot) -> bool:
    xl = max(0, int(obj.x - obj.w * 0.34))
    patch = rgb[
        int(obj.y + obj.h * 0.48) : int(obj.y + obj.h * 1.1),
        xl : int(obj.x + obj.w * 0.34),
    ]
    bright = (patch.min(axis=2) > 140) & (patch.mean(axis=2) > 198)
    return bool(bright.sum() > 0.037 * obj.w * obj.h)


def _marked_row(rgb: np.ndarray, objects: list[Spot]) -> tuple[list[Spot], int] | None:
    """Acquire only when a unique raised object exposes a bright marker beneath it."""
    for obj in objects:
        if not _marker(rgb, obj):
            continue
        row = sorted(
            (s for s in objects if _similar(s, obj) and abs(s.y - obj.y) < obj.h),
            key=lambda s: s.x,
        )
        if not 3 <= len(row) <= 9:
            continue
        others = [s for s in row if s is not obj]
        baseline = median(s.y for s in others)
        if baseline - obj.y < 0.19 * obj.h or any(
            abs(s.y - baseline) > 0.22 * obj.h for s in others
        ):
            continue
        gaps = [b.x - a.x for a, b in zip(row, row[1:])]
        if min(gaps) < 1.1 * obj.w or max(gaps) > min(gaps) * 1.3:
            continue
        if not any(_marker(rgb, s) for s in others):
            return row, row.index(obj)
    return None


@dataclass
class _Track:
    spot: Spot
    ts: float
    vx: float = 0
    vy: float = 0

    def predict(self, ts: float) -> tuple[float, float]:
        dt = min(0.28, max(0.0, ts - self.ts))
        return self.spot.x + self.vx * dt, self.spot.y + self.vy * dt

    def observe(self, spot: Spot, ts: float) -> None:
        dt = max(0.035, ts - self.ts)
        self.vx = (spot.x - self.spot.x) / dt
        self.vy = (spot.y - self.spot.y) / dt
        self.spot, self.ts = spot, ts


def _assign(tracks: list[_Track], objects: list[Spot], ts: float) -> dict[int, Spot]:
    """Reserve stationary matches first, then match extrapolated paths through crossings."""
    costs = []
    for i, t in enumerate(tracks):
        x, y = t.predict(ts)
        for j, obj in enumerate(objects):
            d = math.hypot(x - obj.x, y - obj.y)
            old = math.hypot(t.spot.x - obj.x, t.spot.y - obj.y)
            # An unmoved point is stronger evidence than an extrapolated crossing.
            cost = (
                0.1 * old
                if old < 2 and math.hypot(x - t.spot.x, y - t.spot.y) < 3
                else d
            )
            # During a crossing the nearest identical patch may be the other
            # object returning into this one's old position. Reject abrupt
            # reversals only as a soft preference, never invent a detection.
            travel = x - t.spot.x
            if (
                abs(travel) > 0.5 * t.spot.w
                and (obj.x - t.spot.x) * travel < 0.2 * travel**2
            ):
                cost += min(abs(travel) * 0.8, t.spot.w * 1.6)
            if d < max(2.7 * t.spot.w, abs(travel)):
                costs.append((cost, i, j))
    if len(objects) < len(tracks):
        # A single connected patch can hide two objects. Do not assign a tied
        # observation to one at random and thereby erase its previous velocity.
        ambiguous = set()
        for j, obj in enumerate(objects):
            distances = sorted(cost for cost, _, k in costs if k == j)
            if (
                len(distances) >= 2
                and distances[1] < obj.w
                and distances[1] - distances[0] < 0.3 * obj.w
            ):
                ambiguous.add(j)
        costs = [(cost, i, j) for cost, i, j in costs if j not in ambiguous]
    matched: dict[int, Spot] = {}
    used: set[int] = set()
    for _, i, j in sorted(costs):
        if i not in matched and j not in used:
            matched[i] = objects[j]
            used.add(j)
    return matched


class MarkerTracker:
    """Supply a visual hint only. Never redirect a click or override the user."""

    def __init__(self) -> None:
        self._tracks: list[_Track] = []
        self._reference: Spot
        self._target = 0
        self._seen = -math.inf
        self._acquired = -math.inf
        self._image_size = (0, 0)
        self._shape = (0, 0)
        self._moved = False

    def _ingest(self, frame: ScreenFrame) -> None:
        ts = frame.ts
        if not math.isfinite(ts) or ts <= self._seen:
            return
        if ts - self._seen > 1.25:
            self._tracks.clear()
        self._seen = ts
        try:
            rgb = _pixels(frame.jpeg_bytes)
        except (ValueError, OSError):
            self._tracks.clear()
            return
        if self._image_size != (frame.width, frame.height) or ts - self._acquired > 18:
            self._tracks.clear()
        self._image_size = (frame.width, frame.height)
        self._shape = rgb.shape[:2]
        objects = _components(rgb)
        if not objects or len(objects) > 40:
            self._tracks.clear()
            return
        marked = _marked_row(rgb, objects)
        if marked is not None:
            row, self._target = marked
            self._tracks = [_Track(obj, ts) for obj in row]
            self._reference = row[self._target]
            self._acquired, self._moved = ts, False
            return
        if not self._tracks:
            return
        nearby = [s for s in objects if _similar(s, self._reference)]
        matches = _assign(self._tracks, nearby, ts)
        for i, spot in matches.items():
            track = self._tracks[i]
            if abs(spot.x - track.spot.x) >= max(2, spot.w * 0.10):
                self._moved = True
            track.observe(spot, ts)
        # Tolerate a brief merge. Never report extrapolated coordinates as observed.
        if ts - self._tracks[self._target].ts > 0.42:
            self._tracks.clear()

    def update(self, frames: Sequence[ScreenFrame], coord_space: str) -> str:
        for frame in frames:
            self._ingest(frame)
        if not frames or not self._tracks or not self._moved:
            return ""
        target = self._tracks[self._target]
        if target.ts != self._seen or frames[-1].ts != self._seen:
            return ""
        width, height = self._image_size if coord_space == "pixel" else (1000, 1000)
        h, w = self._shape
        x, y = round(target.spot.x * width / w), round(target.spot.y * height / h)
        return (
            f"Visual tracker: the object initially raised over the bright marker is now estimated "
            f"at ({x}, {y}) in the latest frame. Follow this identity across crossings. "
            "Observe the current screen for when to act; disregard this estimate if contradicted."
        )
