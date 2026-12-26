"""Select recent visual evidence for opt-in real-time decisions.

The last frame remains unmodified for coordinate grounding. Earlier frames
provide temporal context only. This module never reads application state.
"""
from __future__ import annotations

from dataclasses import dataclass
import io
from collections.abc import Sequence

import numpy as np
from PIL import Image, UnidentifiedImageError

from ..types import ScreenFrame

_SIZE = (160, 90)
_CHANGE_THRESHOLD = 18
_HORIZON_SECONDS = 2.0


@dataclass(frozen=True)
class MotionSelection:
    frames: tuple[ScreenFrame, ...]
    context: str
    change_ratio: float


def _thumbnail(frame: ScreenFrame) -> np.ndarray | None:
    try:
        with Image.open(io.BytesIO(frame.jpeg_bytes)) as im:
            # JPEG decoders can often avoid decoding the full-size image.
            im.draft("L", _SIZE)
            return np.asarray(im.convert("L").resize(_SIZE, Image.Resampling.BILINEAR), dtype=np.int16)
    except (OSError, ValueError, UnidentifiedImageError):
        return None


def _motion_hint(previous: np.ndarray, current: np.ndarray) -> tuple[int, int] | None:
    """Estimate dominant local translation in thumbnail pixels.

    Match textured changed blocks within a small search window. Reject
    ambiguous or inconsistent matches; animation, scrolling and cuts can
    otherwise produce misleading directions. This is a scene-level hint only.
    """
    radius, block, stride = 6, 8, 12
    h, w = current.shape
    padded = np.pad(previous, radius, mode="edge")
    candidates: list[tuple[int, int, float]] = []
    for y in range(radius, h - block - radius + 1, stride):
        for x in range(radius, w - block - radius + 1, stride):
            tile = current[y:y + block, x:x + block]
            old = previous[y:y + block, x:x + block]
            stationary = float(np.abs(tile - old).mean())
            if stationary < 12 or float(tile.std()) < 12:
                continue
            region = padded[y:y + block + 2 * radius, x:x + block + 2 * radius]
            windows = np.lib.stride_tricks.sliding_window_view(region, (block, block))
            errors = np.abs(windows - tile).mean(axis=(-1, -2))
            yy, xx = np.unravel_index(int(errors.argmin()), errors.shape)
            best = float(errors[yy, xx])
            if best > 24 or stationary - best < 4 or best > stationary * .75:
                continue
            # A repeated texture has many equally good matches.
            other = errors.copy()
            other[max(0, yy - 1):yy + 2, max(0, xx - 1):xx + 2] = np.inf
            if float(other.min()) - best < 2:
                continue
            candidates.append((radius - int(xx), radius - int(yy), stationary - best))
    if len(candidates) < 2:
        return None
    # Vote in small displacement bins and require a clear consensus.
    votes: dict[tuple[int, int], list[tuple[int, int, float]]] = {}
    for dx, dy, weight in candidates:
        votes.setdefault((round(dx / 2), round(dy / 2)), []).append((dx, dy, weight))
    winner = max(votes.values(), key=lambda group: sum(v[2] for v in group))
    if len(winner) < 2 or len(winner) / len(candidates) < .5:
        return None
    dx = round(sum(v[0] for v in winner) / len(winner))
    dy = round(sum(v[1] for v in winner) / len(winner))
    return (dx, dy) if dx or dy else None


def select_motion_frames(frames: Sequence[ScreenFrame], max_frames: int = 3) -> MotionSelection:
    """Select temporally diverse recent frames, always retaining the latest.

    Input order is capture order. Selection uses thumbnail pixel changes and
    elapsed time, retaining an intermediate view when a scene changes quickly.
    Invalid images are ignored for scoring and never replace the latest frame.
    """
    if not frames:
        return MotionSelection((), "", 0.0)
    latest = frames[-1]
    if max_frames <= 1 or len(frames) == 1:
        return MotionSelection((latest,), "", 0.0)
    # The queue is bounded independently, even if a caller supplies a long list.
    recent = [f for f in frames[-24:] if 0 <= latest.ts - f.ts <= _HORIZON_SECONDS]
    if not recent or recent[-1] is not latest:
        recent.append(latest)
    thumbs = [_thumbnail(f) for f in recent]
    valid = [(f, t) for f, t in zip(recent, thumbs) if t is not None]
    if len(valid) < 2 or valid[-1][0] is not latest:
        return MotionSelection((latest,), "", 0.0)
    recent = [f for f, _ in valid]
    arrays = [t for _, t in valid]
    changes = [float((np.abs(a - b) >= _CHANGE_THRESHOLD).mean()) for a, b in zip(arrays, arrays[1:])]
    # Ignore JPEG noise. Keep time separation as a small tie breaker so that
    # static scenes do not consume extra image tokens.
    significant = [v if v >= .001 else 0.0 for v in changes]
    if not any(significant):
        return MotionSelection((latest,), "", max(changes, default=0.0))
    cumulative = [0.0]
    for v in significant:
        cumulative.append(cumulative[-1] + v ** .5)
    count = min(max_frames, len(recent))
    indices = {0, len(recent) - 1}
    for k in range(1, count - 1):
        target = cumulative[-1] * k / (count - 1)
        choices = [i for i in range(1, len(recent) - 1) if i not in indices]
        if not choices:
            break
        indices.add(min(choices, key=lambda i: abs(cumulative[i] - target)))
    picked = sorted(indices)
    # Drop visually redundant views, favouring the newest full-resolution one.
    keep = [picked[-1]]
    for i in reversed(picked[:-1]):
        if float((np.abs(arrays[i] - arrays[keep[-1]]) >= _CHANGE_THRESHOLD).mean()) >= .001:
            keep.append(i)
    keep.reverse()
    selected = tuple(recent[i] for i in keep)
    if len(selected) < 2:
        return MotionSelection((latest,), "", max(changes, default=0.0))
    offsets = ", ".join(f"{max(0.0, latest.ts - f.ts):.2f}s ago" for f in selected[:-1])
    context = (f"Visual history, oldest to newest: {offsets}, then current frame. "
               "Use the current frame for action coordinates.")
    # Use only the most recent pair for direction and suppress unreliable estimates.
    hint = _motion_hint(arrays[keep[-2]], arrays[keep[-1]])
    if hint is not None:
        dx, dy = hint
        sx = "right" if dx > 0 else "left" if dx < 0 else ""
        sy = "down" if dy > 0 else "up" if dy < 0 else ""
        direction = " and ".join(d for d in (sx, sy) if d)
        context += f" Some scene blocks moved {direction} between the last two views."
    return MotionSelection(selected, context, max(changes, default=0.0))
