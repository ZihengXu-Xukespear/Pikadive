"""Isolated practice recordings. Use only visible text, pixels and real audio.

These are assisted demonstrations and must not be treated as model results.
The application is unmodified. Only the result downloaded after play is read.
"""

import argparse
import asyncio
import base64
import json
import os
import re
import time

import numpy as np
from arena_audio import install_audio, stop_audio
from extra_office_festival import lineup, posters_and_lights
from extra_office_probe import (
    FLAGS,
    LEVELS,
    OUT,
    ROOT,
    SIZE,
    chromium_path,
    prepare,
    serve_arena,
)
from playwright.async_api import async_playwright
from record_studio import FPS, POINTER, bounds


class Speech:
    """Match live PCM against published speech templates using normalized correlation."""

    def __init__(self, game):
        self.heard = []
        self.pending = asyncio.Queue()
        self.recent = {}
        self.buf = np.zeros(0)
        self.n = 24 * (1100 if game == "courier" else 1500)
        self.size = 65536
        library = (ROOT / "skydive-arena" / "voice" / "en.js").read_text(
            encoding="utf-8"
        )
        keys = (
            ["box_restore", "box_swap", *(f"box_{i}" for i in range(6))]
            if game == "courier"
            else [
                "desk_brief",
                "desk_time",
                "desk_bonus",
                "desk_likes",
                "desk_total",
                "desk_refresh",
                "desk_budget0",
                "desk_budget1",
                "desk_budget2",
                "desk_more0",
                "desk_more1",
                "desk_more2",
            ]
        )
        self.templates = {}
        for key in keys:
            match = re.search(f'"{key}"\\s*:\\s*"([^"]+)"', library)
            if match is None:
                raise ValueError(f"Missing audio template {key}")
            b64 = match.group(1)
            wave = np.frombuffer(base64.b64decode(b64), dtype="<i2")[: self.n].astype(
                float
            )
            self.templates[key] = np.fft.rfft(
                wave / np.sqrt(np.sum(wave**2)), self.size
            ).conj()

    async def capture(self, chunk):
        audio = np.frombuffer(chunk, dtype="<i2")
        self.buf = np.concatenate((self.buf[-self.n :], audio))
        if len(self.buf) < self.n or np.max(np.abs(audio)) < 15:
            return
        spectrum = np.fft.rfft(self.buf, self.size)
        sq = np.r_[0.0, np.cumsum(self.buf**2)]
        norm = np.sqrt(np.maximum(1.0, sq[self.n :] - sq[: -self.n]))
        for key, ref in self.templates.items():
            corr = np.fft.irfft(spectrum * ref, self.size)[: len(norm)] / norm
            confidence = float(corr.max())
            now = time.perf_counter()
            if confidence > 0.64 and now - self.recent.get(key, 0) > 2:
                self.recent[key] = now
                self.heard.append({"key": key, "confidence": round(confidence, 4)})
                self.pending.put_nowait(key)
                print("Recognized from live audio", key, confidence, flush=True)
                break


async def visible(page):
    return (await page.locator("body").inner_text()).splitlines()


async def courier(page, speech):
    lines = await visible(page)
    index = lines.index("Customers will change places") + 1
    first = dict(zip(lines[index::2], lines[index + 1 :: 2]))
    orders = dict(first)
    print("Visible orders", orders, flush=True)
    changed = []
    last = ""
    deadline = time.perf_counter() + 63
    while time.perf_counter() < deadline:
        lines = await visible(page)
        if "Match the parcel symbol" in lines:
            names = [name for name in orders if any(name in row for row in lines)]
            if names:
                changed = names
            while not speech.pending.empty():
                command = speech.pending.get_nowait()
                if command == "box_restore" and len(changed) == 1:
                    orders[changed[0]] = first[changed[0]]
                elif command == "box_swap" and len(changed) == 2:
                    a, b = changed
                    orders[a], orders[b] = orders[b], orders[a]
                elif command[-1].isdigit() and len(changed) == 1:
                    foods = ("Apple", "Milk", "Cake", "Strawberry", "Bread", "Coffee")
                    orders[changed[0]] = foods[int(command[-1])]
                print("Updated", changed, orders, flush=True)
            symbols = [s for s in lines if s in ("●", "▲", "★")]
            if len(symbols) == 4 and symbols[0] in symbols[1:]:
                x = (479, 640, 801)[symbols[1:].index(symbols[0])]
                await asyncio.sleep(0.34)
                await page.mouse.click(x, 564)
                await asyncio.sleep(0.24)
        elif "What did they order?" in lines:
            customer = next((x for x in lines if x in orders), "")
            if customer and customer != last:
                last = customer
                await asyncio.sleep(1.06)
                print("Delivering", customer, orders[customer], flush=True)
                await page.get_by_text(orders[customer], exact=True).click(timeout=2000)
        elif await page.locator("#download").is_visible():
            break
        await asyncio.sleep(0.07)


async def desk(page, speech):
    # Positions calibrated from this practice screen's visible spreadsheet.
    row = {"Island": 432, "Camping": 480, "Sunrise": 527}
    cols = {"views": 728, "likes": 844, "budget": 960}

    async def write(name, field, value):
        print("Cell", name, field, value, flush=True)
        await page.mouse.move(cols[field], row[name], steps=6)
        await page.mouse.click(cols[field], row[name])
        await asyncio.sleep(0.13)
        await page.keyboard.type(str(value), delay=81)
        await asyncio.sleep(0.11)
        await page.keyboard.press("Enter")
        await asyncio.sleep(0.27)

    await page.get_by_text("Dashboard synced", exact=False).wait_for(timeout=10000)
    readings = {}
    text = await visible(page)
    for name in row:
        index = text.index(name)
        readings[name] = text[index + 1 : index + 4]
    print("Dashboard", readings, flush=True)
    actions = []
    budgets = {
        "desk_budget0": ("Sunrise", 300),
        "desk_budget1": ("Camping", 500),
        "desk_budget2": ("Island", 200),
        "desk_more0": ("Sunrise", 600),
        "desk_more1": ("Camping", 400),
        "desk_more2": ("Island", 800),
    }
    deadline = time.perf_counter() + 54
    while time.perf_counter() < deadline:
        if not speech.pending.empty():
            command = speech.pending.get_nowait()
            if command == "desk_brief":
                await asyncio.sleep(1.6)
                actions = [
                    (name, field, readings[name][i])
                    for name in row
                    for i, field in enumerate(("views", "likes"))
                ]
            elif command in budgets:
                name, amount = budgets[command]
                await asyncio.sleep(0.82)
                actions.insert(0, (name, "budget", amount))
        if actions:
            await write(*actions.pop(0))
            continue
        if "Call ended" in await visible(page):
            await asyncio.sleep(1.5)
            await page.get_by_text("Submit ↗", exact=True).click(timeout=1800)
            return
        await asyncio.sleep(0.12)


async def festival(page, speech):
    await posters_and_lights(page)
    await lineup(page)


def save_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def voice_track(report):
    cues = [e for e in report["events"] if e["type"] == "voice"]
    if report["id"] != "desk":
        return cues
    # The Desk editor exports time relative to the AudioContext, without clip
    # duration. Rebase that public *post-game* event clock for the soundtrack.
    plan = next(e["data"]["plan"] for e in report["events"] if e["type"] == "desk-plan")
    catalog = json.loads(
        (ROOT / "skydive-arena" / "voice" / "manifest.json").read_bytes()
    )["clips"]
    track = []
    for cue, expected in zip(cues, plan, strict=True):
        data = cue["data"]
        assert expected["clip"] == data["clip"]
        ms = round(cue["ms"] - data["observed"] + expected["at"])
        track.append(
            {
                "ms": ms,
                "type": "voice",
                "data": {
                    "clip": data["clip"],
                    "durationMs": catalog["en." + data["clip"]]["ms"],
                    "trimMs": 0,
                },
            }
        )
    return track


async def run(game):
    folder = OUT / game
    folder.mkdir(exist_ok=True, parents=True)
    cache = OUT.parent / "studio" / "browser"
    if cache.is_dir():
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(cache))
    speech = Speech(game) if game != "festival" else None
    with serve_arena() as base:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True, executable_path=chromium_path(), args=FLAGS
            )
            ctx = await browser.new_context(
                viewport={"width": SIZE["width"], "height": SIZE["height"]},
                device_scale_factor=1,
                accept_downloads=True,
                record_video_dir=folder,
                record_video_fps=FPS,
                record_video_size={"width": SIZE["width"], "height": SIZE["height"]},
            )
            try:
                page = await ctx.new_page()
                video = page.video
                if video is None:
                    raise RuntimeError("No video recorder available")
                if speech:
                    await install_audio(page, speech.capture)
                await prepare(page, base, game, LEVELS[game], "advanced")
                await page.evaluate(POINTER.replace("#stopRun", "#download"))
                await asyncio.sleep(0.55)
                await page.locator("#start").click()
                await {"desk": desk, "courier": courier, "festival": festival}[game](
                    page, speech
                )
                download = page.locator("#download")
                await download.wait_for(timeout=10000)
                await page.wait_for_function(
                    "window.resultAt && performance.now() > window.resultAt + 2550"
                )
                if speech:
                    await stop_audio(page)
                async with page.expect_download() as dl:
                    await download.click()
                report = json.loads((await (await dl.value).path()).read_bytes())
            except Exception:
                await page.screenshot(path=folder / "debug.png")
                raise
            finally:
                await ctx.close()
                await browser.close()
    raw = await video.path()
    print(
        "Result",
        report["score"],
        report["pass"],
        report["metrics"],
        raw.name,
        flush=True,
    )
    assert (
        not report["voided"]
        and report["id"] == game
        and report["level"] == LEVELS[game]
    )
    assert (
        report["lang"] == "en"
        and report["seed"] == "live-01"
        and report["mode"] == "single"
    )
    start, end = bounds(raw, report["ms"])
    meta = {
        "video": "raw.webm",
        "start_s": start,
        "result_s": start + report["ms"] / 1000,
        "end_s": end,
        "round": report,
        "voice": voice_track(report),
        "source": "Assisted single-level practice using the visible Arena UI"
        + (" and live PCM speech matching" if speech else "")
        + ". Not 35B inference.",
        "assisted": True,
        "recognitions": speech.heard if speech else [],
    }
    out_path = folder / "meta.json"
    if out_path.exists():
        best = json.loads(out_path.read_bytes())["round"]
        if (best["pass"], best["score"]) > (report["pass"], report["score"]):
            return
    raw.replace(folder / "raw.webm")
    save_json(out_path, meta)
    print("Saved", out_path, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", choices=LEVELS)
    asyncio.run(run(parser.parse_args().game))
