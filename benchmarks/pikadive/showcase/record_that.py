"""Film a B1 L5 assisted walkthrough using rendered pixels and audible PCM only.

The post-game download is for verification and timed dubbing, never for play.
Run locally with the same Python / Playwright environment as arena_run.py.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image
from playwright.async_api import async_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from arena_audio import install_audio, stop_audio
from arena_run import ARENA, chromium_path, serve_arena

SAMPLES = 24000
SIZE = {"width": 1280, "height": 800}
OFFSETS = {"that_fix": -1, "that_forward": 2, "that_back": -2}
CURSOR = "document.addEventListener('DOMContentLoaded',()=>{\n  let p=document.createElement('div');\n  p.style.cssText='pointer-events:none;z-index:2147483647;position:fixed;left:-32px;top:-32px;width:19px;height:19px;border-radius:50%;background:#ffcf23;box-shadow:0 0 0 2px #251722,0 1px 8px #140f3444;border:2px solid #fff;';\n  document.body.appendChild(p);\n  addEventListener('pointermove',e=>{p.style.left=(e.clientX-9)+'px';p.style.top=(e.clientY-9)+'px'},true);\n  addEventListener('pointerdown',()=>p.animate([{transform:'scale(.72)',boxShadow:'0 0 0 2px #2b1d22,0 0 0 0 #ffcf23'},{transform:'scale(1)',boxShadow:'0 0 0 2px #2b1d22,0 0 0 20px #ffcf2300'}],{duration:480}),true);\n})"


def cue_audio():
    raw = (ARENA / "voice" / "en.js").read_text(encoding="utf-8")
    clips = json.loads(raw[raw.index('{"that_pick"') :].rstrip(";\n\r "))
    return {k: np.frombuffer(base64.b64decode(clips[k]), dtype="<i2") for k in OFFSETS}


def classify(pcm, library):
    def envelope(v):
        v = v[: len(v) // 240 * 240].astype(float).reshape(-1, 240)
        e = np.sqrt(np.mean(v * v, axis=1))
        return e / (np.linalg.norm(e) + 0.00001)

    heard = envelope(np.frombuffer(pcm, dtype="<i2"))
    scores = {
        k: float(np.correlate(heard, envelope(v), "full").max())
        for k, v in library.items()
    }
    print("Spoken cue similarity:", scores, flush=True)
    best = max(scores, key=scores.__getitem__)
    if scores[best] < 0.75:
        raise RuntimeError("Could not identify the spoken request")
    return best


def patch(img, area):
    return np.asarray(
        img.crop(area).resize((60, 40), Image.Resampling.BILINEAR), dtype=float
    )


def index_now(rgb):
    # Count the pink ticks visible at the bottom of the picture.
    line = rgb[726, 395:885]
    yes = (line[:, 0] > 221) & (line[:, 1] < 181) & (line[:, 2] > 150)
    return round(yes.sum() / 39)


def measure_start(video):
    """Align the video to the first pink tick, independently of file finalization."""
    pixels = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(video),
            "-t",
            "10",
            "-vf",
            "fps=25,crop=490:4:394:724",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "pipe:1",
        ]
    )
    rgb = np.frombuffer(pixels, dtype=np.uint8).reshape(-1, 4, 490, 3)[:, 2]
    pink = (rgb[:, :, 0] > 221) & (rgb[:, :, 1] < 181) & (rgb[:, :, 2] > 150)
    count = pink.sum(axis=1)
    starts = np.flatnonzero((count >= 33) & (count < 50))
    if not len(starts):
        raise ValueError("Missing first slideshow frame")
    return float(starts[0]) / 25


async def play(out):
    library = cue_audio()
    out.mkdir(parents=True, exist_ok=True)
    with serve_arena() as base:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                executable_path=chromium_path(),
                headless=True,
                args=["--mute-audio", "--disable-renderer-backgrounding"],
            )
            ctx = await browser.new_context(
                viewport={"width": SIZE["width"], "height": SIZE["height"]},
                record_video_dir=str(out),
                record_video_size={"width": SIZE["width"], "height": SIZE["height"]},
                accept_downloads=True,
            )
            await ctx.add_init_script(CURSOR)
            page = await ctx.new_page()
            recorded = bytearray()
            onset = None
            current = 0
            recent = {}
            samples = []

            async def on_pcm(data):
                nonlocal onset
                recorded.extend(data)
                if (
                    onset is None
                    and np.max(np.abs(np.frombuffer(data, dtype="<i2"))) > 550
                ):
                    onset = current
                    print("Voice onset, photo", onset, flush=True)

            await install_audio(page, on_pcm)
            await page.goto(base + "/index.html?lang=en#that")
            await page.locator("#choose").click()
            for selector in (
                "#role [data-value=human]",
                "#mode [data-value=single]",
                "#level [data-value='5']",
                "#seedMode [data-value=official]",
                "#save",
            ):
                await page.locator(selector).click(timeout=3000)
            await page.mouse.move(28, 35)
            await asyncio.sleep(0.6)
            start = time.monotonic()
            await page.locator("#start").click()
            await page.mouse.move(43, 45)
            try:
                for r in range(3):
                    recent.clear()
                    recorded.clear()
                    onset, current = None, 0
                    while time.monotonic() < start + 70:
                        img = Image.open(
                            io.BytesIO(await page.screenshot(type="jpeg", quality=88))
                        )
                        rgb = np.asarray(img)
                        ix = index_now(rgb)
                        if ix and rgb[235, 458, 0] > 220:
                            current = ix
                            if ix not in recent:
                                recent[ix] = patch(img, (340, 246, 940, 646))
                                print(
                                    round(time.monotonic() - start, 3), ix, flush=True
                                )
                        # Grid of four, four, then one postcard. Look for its cream borders.
                        if (
                            len(recent) >= 8
                            and np.min(rgb[[191, 378, 560], [205, 205, 544]]) > 204
                        ):
                            break
                        await asyncio.sleep(0.028)
                    else:
                        raise RuntimeError("No photo grid found")
                    await asyncio.sleep(0.25)
                    img = Image.open(io.BytesIO(await page.screenshot(type="png")))
                    img.save(out / f"wall-{r + 1}.png")
                    cue = classify(recorded, library)
                    if onset is None:
                        raise RuntimeError("Missing synchronized voice onset")
                    target = recent[onset + OFFSETS[cue]]
                    cells = [
                        (x, y) for y in [196, 381] for x in [167, 412, 658, 904]
                    ] + [(535, 565)]
                    errors = [
                        float(
                            np.abs(patch(img, (x, y, x + 209, y + 139)) - target).mean()
                        )
                        for x, y in cells
                    ]
                    pick = int(np.argmin(errors))
                    print(
                        "round",
                        r + 1,
                        "photo",
                        onset,
                        "cue",
                        cue,
                        "choice",
                        pick + 1,
                        "MAE",
                        np.round(errors, 1),
                        flush=True,
                    )
                    x, y = cells[pick]
                    await page.mouse.move(x + 105, y + 68, steps=12)
                    await asyncio.sleep(0.25)
                    await page.mouse.click(x + 105, y + 68)
                    samples.append({"cue": cue, "anchor": onset, "cell": pick + 1})
                    await asyncio.sleep(0.5)
                    await page.mouse.move(43, 45, steps=9)
                await page.locator("#download").wait_for(timeout=6500)
                await asyncio.sleep(2.0)
                async with page.expect_download() as info:
                    await page.locator("#download").click()
                await (await info.value).save_as(out / "that.arena-export.json")
                await stop_audio(page)
            finally:
                video = page.video
                if video is None:
                    raise RuntimeError("Video recording is unavailable")
                await ctx.close()
                await video.save_as(out / "that.webm")
                await browser.close()
            report = json.loads(
                (out / "that.arena-export.json").read_text(encoding="utf8")
            )
            end = float(
                await asyncio.to_thread(
                    subprocess.check_output,
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-show_entries",
                        "format=duration",
                        "-of",
                        "csv=p=0",
                        str(out / "that.webm"),
                    ],
                )
            )
            start_s = await asyncio.to_thread(measure_start, out / "that.webm")
            result_s = start_s + report["ms"] / 1000
            meta = {
                "video": "that.webm",
                "start_s": start_s,
                "result_s": result_s,
                "end_s": min(result_s + 2.08, end - 0.12),
                "score": report["score"],
                "rounds": samples,
                "source": "Visual match + heard voice templates, assisted practice",
                "round": report,
            }
            meta["pass"] = report["pass"] and not report["voided"]
            (out / "that.json").write_text(json.dumps(meta, indent=2), encoding="utf8")
            print(
                "Result", report["metrics"], report["score"], meta["pass"], flush=True
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    asyncio.run(play(parser.parse_args().out))
