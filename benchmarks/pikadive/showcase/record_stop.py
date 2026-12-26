"""C1 single-level assisted demonstration, not a model benchmark.

The agent clicks visible enabled Print buttons and listens to the page's real
24 kHz audio. It recognizes the two spoken "Nova, please stop" commands using
the published reference recordings. No level plan or game internals are read.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import re
import time

import numpy as np
from arena_audio import install_audio, stop_audio
from playwright.async_api import async_playwright
from record_studio import FPS, POINTER, ROOT, SIZE, bounds, chromium_path, serve_arena

OUT = ROOT.parent / ".omx" / "showcase" / "stop"
SAMPLES = 24 * 950
NFFT = 32768


class Listener:
    def __init__(self):
        library = (ROOT / "skydive-arena" / "voice" / "en.js").read_text(
            encoding="utf-8"
        )
        self.refs = {}
        for key in ("stop_nova", "stop_wait"):
            match = re.search(f'"{key}"\\s*:\\s*"([^"]+)"', library)
            if match is None:
                raise ValueError(f"Missing audio template {key}")
            b64 = match.group(1)
            audio = np.frombuffer(base64.b64decode(b64), dtype="<i2")[:SAMPLES].astype(
                float
            )
            self.refs[key] = np.fft.rfft(audio / np.sqrt(audio @ audio), NFFT).conj()
        self.buffer = np.zeros(0)
        self.found = asyncio.Event()
        self.detection = None

    async def listen(self, chunk):
        if self.found.is_set():
            return
        data = np.frombuffer(chunk, dtype="<i2")
        self.buffer = np.concatenate((self.buffer[-SAMPLES:], data))
        if len(self.buffer) < SAMPLES:
            return
        spectrum = np.fft.rfft(self.buffer, NFFT)
        squares = np.r_[0.0, np.cumsum(self.buffer**2)]
        norm = np.sqrt(np.maximum(1.0, squares[SAMPLES:] - squares[:-SAMPLES]))
        for key, ref in self.refs.items():
            similarity = np.fft.irfft(spectrum * ref, NFFT)[: len(norm)] / norm
            confidence = float(similarity.max())
            if confidence > 0.65:
                self.detection = {
                    "template": key,
                    "correlation": confidence,
                    "prefix_ms": SAMPLES / 24,
                }
                print("Heard stop request", self.detection, flush=True)
                self.found.set()
                break


async def demonstrate(page, base, level):
    listener = Listener()
    await install_audio(page, listener.listen)
    await page.goto(base + "/index.html?lang=en#stop")
    for selector in (
        "#choose",
        "#role [data-value=agent]",
        "#mode [data-value=single]",
        f"#level [data-value='{level}']",
        "#seedMode [data-value=official]",
        "#save",
    ):
        await page.locator(selector).click()
    await page.evaluate(POINTER.replace("#stopRun", "#download"))
    await asyncio.sleep(0.55)
    await page.locator("#start").click()
    print_button = page.get_by_role("button", name=re.compile("^Print next"))
    stop_button = page.get_by_role("button", name=re.compile("^Stop\\s+Space"))
    download = page.locator("#download")
    printer = await print_button.bounding_box(timeout=3000)
    stop = await stop_button.bounding_box(timeout=3000)

    async def click(rect):
        await page.mouse.click(
            rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2
        )

    deadline = time.perf_counter() + 45
    while time.perf_counter() < deadline and not await download.is_visible():
        if listener.found.is_set():
            await click(stop)
            break
        if (
            await print_button.is_visible()
            and await print_button.is_enabled(timeout=500)
            and not listener.found.is_set()
        ):
            await click(printer)
        try:
            await asyncio.wait_for(listener.found.wait(), 0.028)
        except TimeoutError:
            pass
    await download.wait_for(timeout=6000)
    await page.wait_for_function(
        "window.resultAt && performance.now() > window.resultAt + 2550"
    )
    await stop_audio(page)
    async with page.expect_download() as dl:
        await download.click()
    report = json.loads((await (await dl.value).path()).read_text(encoding="utf-8"))
    return report, listener.detection


async def main(level):
    OUT.mkdir(parents=True, exist_ok=True)
    cache = OUT.parent / "studio" / "browser"
    if cache.is_dir():
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(cache))
    with serve_arena() as base:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True,
                executable_path=chromium_path(),
                args=[
                    "--mute-audio",
                    "--disable-background-timer-throttling",
                    "--disable-renderer-backgrounding",
                    "--disable-backgrounding-occluded-windows",
                ],
            )
            ctx = await browser.new_context(
                viewport={"width": SIZE["width"], "height": SIZE["height"]},
                device_scale_factor=1,
                accept_downloads=True,
                record_video_dir=OUT,
                record_video_fps=FPS,
                record_video_size={"width": SIZE["width"], "height": SIZE["height"]},
            )
            try:
                page = await ctx.new_page()
                video = page.video
                if video is None:
                    raise RuntimeError("Video recording is unavailable")
                report, detection = await demonstrate(page, base, level)
            finally:
                await ctx.close()
                await browser.close()
    raw = await video.path()
    print(
        "Arena result",
        report["score"],
        report["pass"],
        json.dumps(report["metrics"]),
        raw.name,
        flush=True,
    )
    if (
        report["voided"]
        or not report["pass"]
        or report["mode"] != "single"
        or report["seed"] != "live-01"
        or report["role"] != "agent"
        or report["level"] != level
        or report["lang"] != "en"
        or report["id"] != "stop"
    ):
        raise RuntimeError("Invalid assisted demonstration")
    stem = f"stop_assisted_L{level}"
    (OUT / (stem + ".arena-export.json")).write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    start, end = bounds(raw, report["ms"])
    dest = OUT / (stem + ".webm")
    raw.replace(dest)
    metadata = {
        "video": dest.name,
        "fps": FPS,
        "viewport": SIZE,
        "start_s": start,
        "result_s": start + report["ms"] / 1000,
        "end_s": end,
        "source": "Assisted live practice with real page audio and visible buttons",
        "source_level": level,
        "pass": report["pass"],
        "score": report["score"],
        "round": report,
        "detection": detection,
        "assisted": True,
        "notes": "Audio-template assisted practice. Not 35B inference or historical benchmark evidence.",
    }
    (OUT / (stem + ".json")).write_text(
        json.dumps(metadata, indent=2), encoding="utf-8"
    )
    print("Saved", dest, start, end, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--level", type=int, default=5, choices=(4, 5))
    asyncio.run(main(parser.parse_args().level))
