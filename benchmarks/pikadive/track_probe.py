"""Synthetic controlled test for marker association through visually identical crossings.

Creates in-memory pixel fixtures. No browser, Arena code, screenshots or models.
The baseline receives the exact initial marker centre and uses the same detector.
"""

from __future__ import annotations

import argparse
import io
import json
import math
from pathlib import Path
import random
import re
import statistics
import time

import numpy as np
from PIL import Image

from skydive_agent.agent.tracking import MarkerTracker, _components, _pixels
from skydive_agent.types import ScreenFrame


def scene(positions, ts, channel, marker=None):
    canvas = np.full((200, 320, 3), 30, dtype=np.uint8)
    for x, y in positions:
        canvas[y - 10 : y + 10, x - 9 : x + 9, channel] = 210
    if marker is not None:
        x, y = positions[marker]
        canvas[y + 11 : y + 19, x - 4 : x + 4] = 244
    out = io.BytesIO()
    Image.fromarray(canvas).save(out, "JPEG", quality=78)
    return ScreenFrame(out.getvalue(), 320, 200, ts=ts)


def trial(seed, steps, crossing_height):
    rng = random.Random(seed)
    count = rng.choice([3, 4, 5, 6, 7])
    xs = [round(35 + i * 250 / (count - 1)) for i in range(count)]
    a, b = rng.sample(range(count), 2)
    marked = [(x, 88 if i == a else 100) for i, x in enumerate(xs)]
    motion = [scene(marked, 0, seed % 3, a)]
    # Two objects exchange places through a smooth arch. Every other object
    # stays on the same row, so long trajectories also pass distractors.
    for k in range(steps + 1):
        t = k / steps
        blend = (1 - math.cos(t * math.pi)) / 2
        dy = round(crossing_height * math.sin(t * math.pi))
        dx = round((xs[b] - xs[a]) * blend)
        positions = [(x, 100) for x in xs]
        positions[a], positions[b] = (xs[a] + dx, 100 - dy), (xs[b] - dx, 100 + dy)
        motion.append(scene(positions, (k + 1) * 0.085, seed % 3))
    return motion, xs[a], xs[b]


def _matches(x, y, expected):
    return x is not None and y is not None and math.hypot(x - expected, y - 100) < 5


def run(n=24, *, validation=False):
    rows = []
    times = []
    for steps in (12, 7, 4):
        for height in (23, 7):
            start_seed = 1000 + len(rows) if validation else 0
            for seed in range(start_seed, start_seed + n):
                frames, initial, expected = trial(seed, steps, height)
                tracker = MarkerTracker()
                x, y = initial, 88
                for frame in frames:
                    objects = _components(_pixels(frame.jpeg_bytes))
                    if objects:
                        obj = min(objects, key=lambda p: math.hypot(p.x - x, p.y - y))
                        x, y = obj.x, obj.y
                    start = time.perf_counter()
                    note = tracker.update([frame], "pixel")
                    times.append((time.perf_counter() - start) * 1000)
                result = re.search(r"at \((\d+), (\d+)\)", note)
                marked = int(result[1]) if result else None
                rows.append(
                    dict(
                        seed=seed,
                        steps=steps,
                        height=height,
                        initial=initial,
                        expected=expected,
                        nearest=x,
                        nearest_y=y,
                        tracker=marked,
                        tracker_y=int(result[2]) if result else None,
                    )
                )
    groups = []
    for steps in (12, 7, 4):
        for height in (23, 7):
            group = [r for r in rows if r["steps"] == steps and r["height"] == height]
            groups.append(
                dict(
                    ms=85 * steps,
                    height=height,
                    n=len(group),
                    no_hint=sum(r["tracker"] is None for r in group),
                    **{
                        k: sum(
                            _matches(r[k], r[k + "_y"], r["expected"]) for r in group
                        )
                        for k in ("nearest", "tracker")
                    },
                )
            )
    return {
        "summary": groups,
        "median_ms": round(statistics.median(times), 3),
        "p95_ms": round(sorted(times)[math.ceil(0.95 * len(times)) - 1], 3),
        "trials": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--validation", action="store_true", help="48 fresh seeds per condition"
    )
    args = parser.parse_args()
    data = run(48 if args.validation else 24, validation=args.validation)
    with args.output.open("x", encoding="utf8") as target:
        json.dump(data, target, indent=2)
    print(data["summary"])
