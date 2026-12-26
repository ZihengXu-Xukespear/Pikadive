"""Record two assisted A2 practice demonstrations through Arena's public UI.

These timed strokes were planned from screenshots at 1280 x 800. They are
not model predictions or official ladder results. Run with the project's
Python environment, Playwright on PYTHONPATH and FFmpeg on PATH. The browser
is headless. Pick a separate output directory for each take.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from itertools import pairwise
from pathlib import Path

import numpy as np
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from arena_run import chromium_path, serve_arena

SIZE = {"width": 1280, "height": 800}

# Time since Start, horizontal camera speed in screen pixels/s, visible
# waypoints at stroke start. Subtract camera motion as the drag progresses.
ROUTES = {
    4: [
        (
            1.5,
            0,
            [(435, 572), (515, 527), (555, 507), (615, 503), (655, 509), (745, 578)],
        ),
        (
            8,
            103,
            [
                (575, 578),
                (655, 516),
                (739, 473),
                (820, 468),
                (925, 473),
                (1000, 512),
                (1093, 538),
            ],
        ),
        (12, 103, [(719, 381), (911, 381)]),
        (
            13.3,
            103,
            [
                (735, 539),
                (811, 492),
                (850, 476),
                (926, 471),
                (961, 481),
                (1034, 560),
                (1060, 595),
            ],
        ),
        (16.6, 103, [(677, 432), (853, 432)]),
        (
            18,
            103,
            [(709, 594), (825, 536), (889, 522), (972, 518), (1041, 522), (1170, 618)],
        ),
    ],
    5: [
        (
            1.1,
            0,
            [
                (430, 571),
                (505, 526),
                (555, 503),
                (600, 502),
                (645, 504),
                (675, 531),
                (730, 599),
                (756, 635),
            ],
        ),
        (5.45, 103, [(660, 474), (847, 474)]),
        (
            7.6,
            103,
            [
                (537, 634),
                (670, 584),
                (706, 568),
                (807, 566),
                (901, 567),
                (1002, 617),
                (1062, 634),
            ],
        ),
        (9.45, 0, [(215, 446), (215, 498)]),
        (
            13,
            103,
            [
                (520, 632),
                (580, 582),
                (704, 489),
                (807, 414),
                (854, 407),
                (923, 407),
                (1039, 474),
            ],
        ),
        (14.5, 0, [(118, 548), (118, 656)]),
        (16.7, 103, [(730, 314), (901, 314)]),
        (18, 103, [(755, 476), (869, 415), (909, 405), (986, 407), (1093, 487)]),
        (21.6, 103, [(671, 324), (851, 324)]),
        (
            23,
            103,
            [(721, 483), (828, 406), (895, 376), (976, 373), (1068, 376), (1219, 443)],
        ),
    ],
}

# A passive pointer graphic only. No access to Arena's canvas or game state.
POINTER = """
() => {
  const cursor = document.createElement('div');
  cursor.style.cssText = 'position:fixed;pointer-events:none;z-index:2147483647;' +
    'left:-60px;top:-60px;transform:translate(-50%,-50%);border-radius:50%;' +
    'width:24px;height:24px;border:2px solid white;background:#ffcb413c;' +
    'box-shadow:0 0 0 1.5px #382019a0,0 2px 6px #23190a55;display:grid;place-items:center';
  const dot = document.createElement('div');
  dot.style.cssText = 'width:6px;height:6px;background:#ffca32;border:1px solid #342115;border-radius:50%';
  cursor.append(dot);
  document.body.append(cursor);
  addEventListener('pointermove', e => {
    cursor.style.left = e.clientX + 'px';
    cursor.style.top = e.clientY + 'px';
  }, true);
  addEventListener('pointerdown', () => {
    cursor.style.background = '#ffbb2288';
    cursor.style.borderColor = '#ffdb53';
    cursor.animate([{scale: 1.7}, {scale: 1}], {duration: 300});
  }, true);
  addEventListener('pointerup', () => {
    cursor.style.background = '#ffcb413c';
    cursor.style.borderColor = 'white';
  }, true);
}
"""


def perform(page, level: int, started: float) -> list[dict]:
    def wait(at: float):
        page.wait_for_timeout(max(0, (started + at - time.perf_counter()) * 1000))

    marks = []
    for at, speed, points in ROUTES[level]:
        # Short vertical swipes reclaim the spent roof/bridge behind us.
        erase = points[0][0] == points[-1][0]
        wait(at - 0.45)
        if erase:
            page.keyboard.press("e")
        page.mouse.move(*points[0], steps=10)
        wait(at)
        page.mouse.down()
        down = time.perf_counter() - started
        for (x, y), (end_x, end_y) in pairwise(points):
            for j in range(1, 5):
                offset = speed * (time.perf_counter() - started - at)
                page.mouse.move(
                    x + (end_x - x) * j / 4 - offset, y + (end_y - y) * j / 4
                )
        page.mouse.up()
        if erase:
            page.keyboard.press("e")
        marks.append(
            {
                "type": "erase"
                if erase
                else "shield"
                if len(points) == 2
                else "bridge",
                "down_s": round(down, 3),
                "up_s": round(time.perf_counter() - started, 3),
            }
        )
    page.mouse.move(1140, 280, steps=12)
    return marks


def video_times(movie: Path) -> dict:
    """Locate the pink sky between the dark menu and the result screen."""
    pixels = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(movie),
            "-vf",
            "fps=25,scale=64:40",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ]
    )
    frames = np.frombuffer(pixels, dtype=np.uint8).reshape((-1, 40, 64, 3))
    sky = frames[:, 17:31, 3:61, 0].mean(axis=(1, 2))
    active = np.flatnonzero((sky > 82) & (sky < 185))
    if not active.size:
        raise RuntimeError("No gameplay found in the video")
    result = int(active[-1]) + 1
    return {
        "start_s": int(active[0]) / 25,
        "result_s": result / 25,
        "end_s": min(result + 48, len(frames)) / 25,
        "duration_s": len(frames) / 25,
        "frames_per_second": 25,
        "timing_source": "Decoded video scene boundaries",
    }


def record(browser, base: str, level: int, output: Path):
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise FileExistsError(f"Choose an empty output directory: {output}")
    context = browser.new_context(
        viewport=SIZE, record_video_dir=str(output), record_video_size=SIZE
    )
    page = context.new_page()
    page.set_default_timeout(10_000)
    video = page.video
    try:
        page.goto(base + "/index.html?lang=en#penguin")
        for selector in (
            "#choose",
            "#role [data-value=agent]",
            "#mode [data-value=single]",
            f"#level [data-value='{level}']",
            "#seedMode [data-value=official]",
            "#save",
        ):
            page.locator(selector).click()
        page.evaluate(POINTER)
        page.wait_for_timeout(500)
        page.get_by_text("Start ▸", exact=True).click()
        started = time.perf_counter()
        marks = perform(page, level, started)
        page.locator("#download").wait_for(state="visible", timeout=110_000)
        page.wait_for_timeout(2100)
        page.screenshot(path=output / "result.png")
        with page.expect_download() as download:
            page.locator("#download").click()
        download.value.save_as(str(output / "arena.json"))
    finally:
        context.close()
    video.save_as(str(output / "raw.webm"))
    video.delete()
    result = json.loads((output / "arena.json").read_text(encoding="utf-8"))
    accepted = all(
        result.get(k) == v
        for k, v in {
            "id": "penguin",
            "mode": "single",
            "seed": "live-01",
            "level": level,
            "role": "agent",
            "pass": True,
            "voided": False,
        }.items()
    )
    meta = {
        "source": "SkyDive-Arena A2 Draw a Way Home, official set, single practice",
        "method": "Screenshot-planned Playwright strokes, assisted demo, no model inference",
        "level": level,
        "accepted": accepted,
        "score": result["score"],
        "metrics": result["metrics"],
        "video": "raw.webm",
        "evidence": "arena.json",
        "viewport": SIZE,
        **video_times(output / "raw.webm"),
        "strokes_relative_to_start": marks,
    }
    (output / "timing.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False), flush=True)
    if not accepted:
        raise RuntimeError(
            "This attempt was not a valid success. Do not use the recording."
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("level", type=int, choices=ROUTES)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with serve_arena() as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chromium_path())
        try:
            record(browser, base, args.level, args.output)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
