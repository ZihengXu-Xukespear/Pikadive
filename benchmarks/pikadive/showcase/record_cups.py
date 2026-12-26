"""Capture original Pikadive A1 input logs on the unmodified Arena ladder.

This is a replay, never a new model evaluation. The only page additions are
an input cursor and a pre-roll sync mark. The browser runs its normal clock.
Run with the MiniSkydive venv, Playwright on PYTHONPATH, and ffmpeg on PATH.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

BENCH = Path(__file__).resolve().parents[1]
OUTPUT = BENCH.parents[2] / ".omx" / "showcase" / "cups"
sys.path[:0] = [str(BENCH.parents[1]), str(BENCH)]
from arena_games import setup, validate_export
from arena_run import chromium_path, serve_arena
from playwright.async_api import async_playwright

SOURCES = {
    "rollback": ("round2/rollback/cups-1798129291137125000.json", [1, 3, 6]),
    "after": ("round2/after/cups-1798120253706770600.json", [9]),
    "results": ("results/cups-1798115284125727800.json", [4]),
}
SIZE = {"width": 1280, "height": 800}
FPS = 25
CURSOR = """() => {
    const cursor = document.createElement('div');
    cursor.style.cssText = 'position:fixed;pointer-events:none;top:0;left:0;z-index:2147483647;display:none';
    cursor.innerHTML = '<svg width="26" height="32" viewBox="0 0 26 32" style="filter:drop-shadow(0 2px 2px #100f20aa)"><path d="M2 2L22 17L13 18L18 28L13 30L8 20L2 26Z" fill="#fff" stroke="#161e37" stroke-width="2" stroke-linejoin="round"/></svg>';
    document.body.append(cursor);
    window.addEventListener('pointermove', e => {
        cursor.style.display = 'block';
        cursor.style.transform = 'translate('+(e.clientX-2)+'px,'+(e.clientY-2)+'px)';
    }, true);
    window.addEventListener('pointerdown', e => {
        const ripple = document.createElement('div');
        ripple.style.cssText = 'pointer-events:none;position:fixed;width:36px;height:36px;z-index:2147483646;border-radius:50%;border:3px solid #ffd34b;box-shadow:0 0 0 1px #2f233f88;box-sizing:border-box;left:'+(e.clientX-18)+'px;top:'+(e.clientY-18)+'px';
        document.body.append(ripple);
        ripple.animate([{transform:'scale(.45)',opacity:1},{transform:'scale(1.8)',opacity:0}],{duration:490,easing:'ease-out'}).onfinish=()=>ripple.remove();
    }, true);
    const marker = document.createElement('div');
    marker.style.cssText = 'position:fixed;top:0;left:0;width:32px;height:32px;background:#ff00ff;pointer-events:none;z-index:2147483647';
    document.body.append(marker);
    return new Promise(resolve => setTimeout(() => {
        marker.remove(); resolve(performance.now());
    }, 650));
}"""


def read_actions(path: Path, source: dict):
    """Align accepted session moves with the finer per-round input timestamps."""
    log = path.with_name(
        "cups-session.txt" if path.parent.name == "results" else "cups.log"
    )
    text = log.read_text(encoding="utf-8")
    matches = re.findall(
        r"(?m)^\+([\d.]+)s (click|move|press) ([\d ]+) accepted=True", text
    )
    events = [
        (round(float(t) * 1000), action, [int(n) for n in args.split()])
        for t, action, args in matches
    ]
    start = events.pop(0)
    assert start[1] == "click"
    rounds = []
    for record in source["rounds"]:
        inputs = []
        for item in record["inputs"]:
            pending = []
            while events[0][1] == "move":
                pending.append(events.pop(0))
            sec, action, args = events.pop(0)
            if item["type"] == "down":
                assert action == "click" and item["b"] == 0
                assert args == [
                    round(59 + 1162 * item["x"]),
                    round(187 + 422 * item["y"]),
                ]
            else:
                assert (
                    item["type"] == "key"
                    and action == "press"
                    and str(args[0]) == item["key"]
                )
            for move_at, move, xy in pending:
                inputs.append((max(0, item["t"] + move_at - sec), move, xy))
            inputs.append((item["t"], action, args))
        rounds.append(inputs)
    assert not events
    return start[2], rounds, log.relative_to(BENCH).as_posix()


def find_sync_frame(movie: Path) -> float:
    """Locate the pre-roll sync mark in the actual 25 fps Playwright stream."""
    pixels = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(movie),
            "-t",
            "30",
            "-an",
            "-vf",
            "crop=16:16:4:4,scale=1:1,format=rgb24",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    frames = [
        i // 3
        for i in range(0, len(pixels), 3)
        if pixels[i] > 185 and pixels[i + 1] < 60 and pixels[i + 2] > 180
    ]
    if len(frames) < 5:
        raise ValueError("Missing video synchronization flash")
    return (max(frames) + 1) / FPS


async def record(browser, base: str, name: str):
    source_path, wanted = SOURCES[name]
    path = BENCH / source_path
    source = json.loads(path.read_text(encoding="utf-8-sig"))
    validate_export("cups", source)
    start, rounds, log = read_actions(path, source)
    context = await browser.new_context(
        viewport=SIZE,
        device_scale_factor=1,
        accept_downloads=True,
        record_video_dir=OUTPUT,
        record_video_size=SIZE,
        record_video_fps=FPS,
    )
    page = await context.new_page()
    video = page.video
    starts = []
    try:
        _, export = await setup(page, base, "cups")
        geometry = await page.evaluate("""() => [document.documentElement.lang,
            stage.clientWidth,stage.clientHeight,stage.getBoundingClientRect().left+stage.clientLeft,
            stage.getBoundingClientRect().top+stage.clientTop]""")
        assert geometry == ["en", 1162, 422, 59, 187]
        marker = await page.evaluate(CURSOR)
        await page.wait_for_timeout(350)
        await page.mouse.click(*start)
        for index, actions in enumerate(rounds):
            await page.wait_for_function(
                "n => G.rec?.idx === n", arg=index, timeout=35000
            )
            now = time.perf_counter()
            t0, elapsed = await page.evaluate(
                "() => [G.roundT0, performance.now()-G.roundT0]"
            )
            starts.append((t0 - marker) / 1000)
            origin = now - elapsed / 1000
            print(name, index + 1, "recording", round(starts[-1], 3), flush=True)
            for ms, action, args in actions:
                await asyncio.sleep(max(0, origin + ms / 1000 - time.perf_counter()))
                if action == "press":
                    await page.keyboard.press(str(args[0]))
                elif action == "move":
                    await page.mouse.move(*args)
                else:
                    await page.mouse.click(*args)
        await page.locator(export).wait_for(state="visible", timeout=35000)
        async with page.expect_download() as download:
            await page.locator(export).click()
        await (await download.value).save_as(OUTPUT / f"{name}.arena.json")
    finally:
        await context.close()
    movie = OUTPUT / f"{name}.webm"
    (await video.path()).replace(movie)
    sync = await asyncio.to_thread(find_sync_frame, movie)
    result = json.loads((OUTPUT / f"{name}.arena.json").read_text(encoding="utf-8-sig"))
    summary = validate_export("cups", result)
    assert result["fingerprint"] == source["fingerprint"]
    clips = []
    for n in wanted:
        i = n - 1
        original, actual = source["rounds"][i], result["rounds"][i]
        assert original["correct"] and actual["correct"] and not actual["flags"]
        for key in ("label", "seed", "scriptHash", "params", "ballFinalSlots", "picks"):
            assert original[key] == actual[key], (name, n, key)

        def signature(seq):
            return [
                {k: v for k, v in item.items() if k not in ("t", "phase")}
                for item in seq
            ]

        assert signature(original["inputs"]) == signature(actual["inputs"])
        # The first 950 ms of a new level retain the preceding round's HUD.
        start_s = round(starts[i] + sync + 0.05, 3)
        opens_level = i > 0 and result["rounds"][i - 1]["level"] != actual["level"]
        clips.append(
            {
                "round": n,
                "level": actual["level"],
                "label": actual["label"],
                "start": start_s,
                "trim_start": round(start_s + (1 if opens_level else 0), 3),
                "end": round(starts[i + 1] + sync - 0.09, 3),
                "movie": movie.name,
                "source": source_path,
                "source_log": log,
                "source_points": original["points"],
                "source_rt_ms": original["rtMs"],
                "replay_points": actual["points"],
                "correct": actual["correct"],
                "outcome": actual["outcome"],
                "picks": actual["picks"],
                "scriptHash": actual["scriptHash"],
                "seed": actual["seed"],
                "params": actual["params"],
                "timeline_ms": actual["timeline"],
                "voice_events": [],
                "origin": "Pikadive 35B official ladder input replay",
            }
        )
    data = {
        "clips": clips,
        "replay_export": f"{name}.arena.json",
        "summary": summary,
        "video": movie.name,
        "fps": FPS,
        "viewport": SIZE,
        "sync_seconds": sync,
        "round_starts_seconds": [round(t + sync, 3) for t in starts],
    }
    (OUTPUT / f"{name}.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        name,
        "verified",
        [(c["label"], c["start"], c["end"]) for c in clips],
        flush=True,
    )


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="*", default=list(SOURCES))
    args = parser.parse_args()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    if (OUTPUT / "runtime").is_dir():
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(OUTPUT / "runtime"))
    with serve_arena() as base:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True,
                executable_path=chromium_path(),
                args=[
                    "--disable-background-timer-throttling",
                    "--disable-renderer-backgrounding",
                    "--disable-backgrounding-occluded-windows",
                ],
            )
            try:
                results = await asyncio.gather(
                    *(record(browser, base, name) for name in args.sources),
                    return_exceptions=True,
                )
                for item in results:
                    if isinstance(item, BaseException):
                        raise item
            finally:
                await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
