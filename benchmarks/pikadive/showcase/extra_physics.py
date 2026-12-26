"""Silent assisted Arena practice reels. These are not model evaluations.

Only standard UI input, visible pixels and the page's outgoing non-musical
audio are used. Rehearsal timings come from watching the same practice film.
Playwright records the whole isolated window, without OS or microphone access.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from arena_audio import _SCRIPT
from record_penguin import POINTER, chromium_path, serve_arena

LEVEL = {"mask": 2, "robot": 1, "foley": 4}
NOW = time.perf_counter


def wait(page, t, seconds):
    page.wait_for_timeout(max(0, int((t + seconds - NOW()) * 1000)))


def foley(page, t):
    """Click the labeled instruments at visible impact times in the reel."""
    wait(page, t, 0.9)
    page.mouse.click(640, 460)
    t = NOW()
    hits = [
        (5.47, 2),
        (8.91, 5),
        (9.34, 2),
        (11.42, 4),
        (14.23, 2),
        (14.94, 4),
        (17.21, 1),
        (20.36, 1),
        (20.86, 4),
        (23.84, 2),
        (27.06, 3),
        (27.61, 2),
        (30.17, 2),
    ]
    for at, key in hits:
        wait(page, t, at - 0.31)
        page.mouse.move(273 + 183.5 * (key - 1), 708, steps=8)
        wait(page, t, at)
        page.keyboard.press(str(key))
        print("Instrument", key, round(NOW() - t, 2), flush=True)
    page.get_by_text("Results", exact=True).wait_for(state="visible", timeout=8000)
    page.wait_for_timeout(530)
    page.mouse.move(640, 430, steps=12)
    page.get_by_text("Results", exact=True).click()


def mask(page, t):
    """Use the visible L2 caption sequence and track the colored ticket edges."""
    # Each cue is ~6.9s including the amber preparation period. The third
    # caption is "Show everything", so there is no pointer contact then.
    fields = [(0.86, 6.86, 0), (7.8, 13.75, 1), (21.52, 27.56, 2), (28.5, 34.5, 0)]
    for begin, end, row in fields:
        wait(page, t, begin)
        y0 = 196 + 167 * row
        previous = None
        down = False
        while NOW() - t < end:
            ts = NOW()
            # Crop locally. A clipped Chromium screenshot can also shrink
            # that frame of the browser video to the clip's height.
            shot = page.screenshot(type="jpeg", quality=85)
            rgb = np.asarray(
                Image.open(io.BytesIO(shot)).crop((84, y0, 1194, y0 + 160))
            )
            red, green, blue = np.moveaxis(rgb, -1, 0)
            if row == 0:
                pixels = (red > 120) & (red < 188) & (green > 208) & (blue > 179)
            elif row == 1:
                pixels = (
                    (red > 150)
                    & (red < 245)
                    & (green > 130)
                    & (green < 232)
                    & (blue > 239)
                )
            else:
                pixels = (red > 202) & (green > 125) & (green < 230) & (blue < 198)
            xs = np.flatnonzero(pixels.sum(axis=0) > 11)
            ys = np.flatnonzero(pixels.sum(axis=1) > 102)
            if len(xs) < 25 or len(ys) < 12:
                continue
            x = 84 + (int(xs[0]) + int(xs[-1])) / 2
            y = y0 + (int(ys[0]) + int(ys[-1])) / 2 + 11
            velocity = 0
            if previous:
                velocity = max(-430, min(430, (x - previous[1]) / (ts - previous[0])))
            previous = ts, x
            x += velocity * min(0.18, (NOW() - ts) * 1.2)
            page.mouse.move(x, y)
            if not down:
                page.mouse.down()
                down = True
        if down:
            page.mouse.up()
        print("Tracked row", row, flush=True)


def robot(page, t):
    """Aim ahead of each block, lower, grasp, lift and follow the visible bin key."""

    def move(origin, destination):
        page.mouse.move(*origin, steps=5)
        page.mouse.down()
        page.mouse.move(*destination, steps=22)
        page.wait_for_timeout(1150)
        page.mouse.up()

    def hold(k, ms):
        page.keyboard.down(k)
        page.wait_for_timeout(ms)
        page.keyboard.up(k)

    previous = (1030, 469)
    wait(page, t, 2.5)
    for at, x, bin_x in [(6.52, 979, 1119), (19.7, 997, 1119), (32.4, 998, 1005)]:
        move(previous, (x, 464))
        wait(page, t, at - 1.3)
        hold("s", 1260)
        page.keyboard.press("Space")
        page.wait_for_timeout(590)
        status = page.locator("body").inner_text().split("Gripper")[-1].splitlines()[0]
        print("Pick", round(NOW() - t, 2), status, flush=True)
        hold("w", 1210)
        previous = (bin_x, 530)
        move((x, 464), previous)
        hold("s", 1450)
        page.keyboard.press("Space")
        page.wait_for_timeout(600)
        if bin_x != 1005:
            hold("w", 1250)


def video_times(path, expected):
    """Locate the cut to the dark results screen after the final action."""
    data = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(path),
            "-vf",
            "fps=25,scale=64:40",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ]
    )
    frames = np.frombuffer(data, np.uint8).reshape(-1, 40, 64, 3)
    bare = frames[:, 9:35, 4:13].mean(axis=(1, 2, 3))
    result = int(np.flatnonzero(np.abs(bare - bare[-1]) > 4)[-1]) + 1
    return {
        "start_s": round(max(0.0, result / 25 - expected), 3),
        "result_s": result / 25,
        "end_s": min(len(frames), result + 50) / 25,
        "duration_s": len(frames) / 25,
    }


def record(game, out):
    out.mkdir(parents=True, exist_ok=True)
    if (out / "raw.webm").exists():
        raise FileExistsError("Use a separate directory for each take")
    level = LEVEL[game]
    bursts = []
    start = None

    def listen(b64):
        if start is None:
            return
        samples = np.frombuffer(base64.b64decode(b64), dtype="<i2")
        if len(samples) and np.max(np.abs(samples)) > 300:
            sec = NOW() - start
            if not bursts or sec > bursts[-1][1] + 0.4:
                bursts.append([round(max(0, sec - 0.09), 3), round(sec, 3)])
            bursts[-1][1] = round(sec, 3)

    with serve_arena() as base, sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=chromium_path(), args=["--enable-unsafe-swiftshader"]
        )
        context = browser.new_context(
            viewport={"width": 1280, "height": 800},
            record_video_dir=str(out),
            record_video_size={"width": 1280, "height": 800},
        )
        page = context.new_page()
        video = page.video
        try:
            if video is None:
                raise RuntimeError("Playwright could not start the video capture")
            if game != "foley":
                page.expose_function("__pikadivePcm", listen)
                page.add_init_script(_SCRIPT)
            page.goto(base + "/index.html?lang=en#" + game)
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
            page.wait_for_timeout(300)
            page.get_by_text("Start ▸", exact=True).click()
            start = NOW()
            {"mask": mask, "foley": foley, "robot": robot}[game](page, start)
            page.locator("#download").wait_for(state="visible", timeout=130_000)
            expected = NOW() - start
            page.wait_for_timeout(2500)
            page.screenshot(path=out / "result.png")
            with page.expect_download() as download:
                page.locator("#download").click()
            download.value.save_as(str(out / "arena.json"))
        finally:
            context.close()
        video.save_as(str(out / "raw.webm"))
        video.delete()
        browser.close()
    report = json.loads((out / "arena.json").read_text(encoding="utf-8"))
    meta = {
        "source": "SkyDive-Arena assisted practice, official set, pre-rehearsed from visible UI, no model inference",
        "video": "raw.webm",
        **video_times(out / "raw.webm", expected),
        "round": report,
        "audio_activity_s": bursts,
    }
    (out / "meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(
        report["score"],
        report["metrics"],
        report["pass"],
        report["voided"],
        bursts,
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", choices=LEVEL)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    record(args.game, args.output)
