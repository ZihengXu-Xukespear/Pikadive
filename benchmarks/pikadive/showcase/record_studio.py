"""Record C2 replays by dispatching archived mouse input in an unmodified Arena.

Run with MiniSkydive's venv and Playwright on PYTHONPATH. Each recording stops
the ladder *after* the selected level's result. Its export is a single verified
round, never a new full-ladder run or a new inference run.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from playwright.async_api import async_playwright

BENCH = Path(__file__).resolve().parents[1]
ROOT = BENCH.parents[1]
OUT = ROOT.parent / ".omx" / "showcase" / "studio"
sys.path[:0] = [str(ROOT), str(BENCH)]
from arena_run import chromium_path, serve_arena

SIZE = {"width": 1280, "height": 800}
FPS = 30
RUNS = {
    "before": ("studio-1798122729961428400.json", (1, 2)),
    "tracking": ("studio-1798128269237043300.json", (2, 3)),
}

# The white timing mark is visible only before Start and after the chosen
# end of the clip. It provides frame-accurate boundaries in the recorded WebM.
# The cursor and short click rings are passive and cannot receive any input.
POINTER = """() => {
  const mark = document.createElement('div');
  mark.style.cssText = 'position:fixed;inset:0 auto auto 0;width:24px;height:24px;' +
    'background:white;pointer-events:none;z-index:2147483647';
  document.body.append(mark);
  window.showEndMark = () => document.body.append(mark);
  const arrow = document.createElement('div');
  arrow.style.cssText = 'display:none;position:fixed;pointer-events:none;z-index:2147483646;' +
    'width:21px;height:26px;filter:drop-shadow(0 1px 2px #0008)';
  arrow.innerHTML = '<svg viewBox="0 0 21 26"><path d="M2 2 L18 14 L11 15 L15 23 L11 24 L7 16 L2 21Z" fill="#fff" stroke="#152235" stroke-width="1.6" stroke-linejoin="round"/></svg>';
  document.body.append(arrow);
  let hide;
  const point = e => {
    arrow.style.display='block';
    arrow.style.left=(e.clientX-2)+'px';
    arrow.style.top=(e.clientY-2)+'px';
    clearTimeout(hide);
    hide=setTimeout(()=>arrow.style.display='none',1200);
  };
  document.querySelector('#start').addEventListener('click', () => {
    mark.remove();
    window.startedAt=performance.now();
    const observer = new MutationObserver(() => {
      if (!document.querySelector('#stopRun')) return;
      observer.disconnect();
      window.resultAt=performance.now();
      setTimeout(window.showEndMark,2200);
    });
    observer.observe(document.body,{childList:true,subtree:true});
    document.addEventListener('pointermove', point, true);
    document.addEventListener('pointerdown', e => {
      point(e);
      const ring=document.createElement('div');
      ring.style.cssText='position:fixed;pointer-events:none;z-index:2147483645;' +
        'width:32px;height:32px;border:3px solid #ffce31;border-radius:50%;' +
        'box-shadow:0 0 0 1px #6e4c44a0;box-sizing:border-box;left:' +
        (e.clientX-16)+'px;top:'+(e.clientY-16)+'px';
      document.body.append(ring);
      ring.animate([{opacity:1,transform:'scale(.45)'},{opacity:0,transform:'scale(1.4)'}],
        {duration:400,easing:'ease-out'}).onfinish=()=>ring.remove();
    },true);
  }, {once:true});
}"""


def bounds(path: Path, round_ms: int) -> tuple[float, float]:
    """Find the contiguous unmarked run between the two setup marks."""
    pixels = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(path),
            "-an",
            "-vf",
            "crop=16:16:4:4,scale=1:1:flags=area,format=gray",
            "-fps_mode",
            "passthrough",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    runs = []
    start = None
    for i, pixel in enumerate(pixels):
        if pixel < 120 and start is None:
            start = i
        elif pixel >= 120 and start is not None:
            runs.append((start, i))
            start = None
    a, b = max(runs, key=lambda pair: pair[1] - pair[0])
    if abs((b - a) / FPS - round_ms / 1000 - 2.2) > 0.5:
        raise RuntimeError(f"Unexpected video timing {a} to {b}, round {round_ms} ms")
    return a / FPS, b / FPS


async def replay(page, base, original):
    await page.goto(base + "/index.html?lang=en#studio")
    for selector in (
        "#choose",
        "#role [data-value=agent]",
        "#mode [data-value=ladder]",
        f"#level [data-value='{original['level']}']",
        "#seedMode [data-value=official]",
        "#save",
    ):
        await page.locator(selector).click()
    if await page.evaluate("document.hidden"):
        raise RuntimeError("Background page would invalidate Arena")
    await page.evaluate(POINTER)
    await asyncio.sleep(0.55)
    await page.locator("#start").click()
    rect = await page.locator("#stage").bounding_box(timeout=3000)
    if not rect:
        raise RuntimeError("Missing stage")
    elapsed = await page.evaluate("performance.now()-window.startedAt")
    epoch = time.perf_counter() - elapsed / 1000
    for ev in original["events"]:
        kind = ev["type"]
        if kind not in ("pointerdown", "pointerup", "pointermove"):
            continue
        x = rect["x"] + ev["data"]["x"] * rect["width"] / 1000
        y = rect["y"] + ev["data"]["y"] * rect["height"] / 560
        target = epoch + ev["ms"] / 1000
        if kind == "pointerdown":
            await asyncio.sleep(max(0, target - time.perf_counter() - 0.025))
            await page.mouse.move(x, y)
        await asyncio.sleep(max(0, target - time.perf_counter()))
        if kind == "pointerdown":
            await page.mouse.down()
        elif kind == "pointermove":
            await page.mouse.move(x, y)
        else:
            await page.mouse.up()
    stop = page.locator("#stopRun")
    await stop.wait_for(timeout=9500)
    await page.wait_for_function(
        "window.resultAt && performance.now() > window.resultAt + 2550"
    )
    await stop.click()
    async with page.expect_download() as dl:
        await page.locator("#download").click()
    return json.loads((await (await dl.value).path()).read_text(encoding="utf-8"))


async def record(browser, base, group, level):
    source = BENCH / "round2" / group / RUNS[group][0]
    original = json.loads(source.read_bytes())["rounds"][level - 1]
    if not original["pass"] or original["voided"] or original["level"] != level:
        raise ValueError("No verified source for this level")
    stem = f"studio_{group}_L{level}"
    video_path = OUT / (stem + ".webm")
    print(stem, "recording", original["ms"], "ms", flush=True)
    ctx = await browser.new_context(
        viewport=SIZE,
        device_scale_factor=1,
        accept_downloads=True,
        record_video_dir=OUT,
        record_video_fps=FPS,
        record_video_size=SIZE,
    )
    try:
        page = await ctx.new_page()
        video = page.video
        report = await replay(page, base, original)
    finally:
        await ctx.close()
    raw = await video.path()
    (OUT / (stem + ".arena-export.json")).write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (played,) = report["rounds"]
    if (
        not played["pass"]
        or played["voided"]
        or any(
            original[k] != played[k]
            for k in (
                "key",
                "id",
                "edition",
                "lang",
                "role",
                "mode",
                "level",
                "seed",
                "version",
            )
        )
    ):
        raise RuntimeError(f"{stem}: invalid replay, raw {raw}, {played['metrics']}")
    start, end = await asyncio.to_thread(bounds, raw, played["ms"])
    raw.replace(video_path)
    meta = {
        "video": video_path.name,
        "fps": FPS,
        "viewport": SIZE,
        "start_s": start,
        "result_s": start + played["ms"] / 1000,
        "end_s": end,
        "source": source.relative_to(ROOT).as_posix(),
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "source_score": original["score"],
        "source_level": level,
        "source_pass": original["pass"],
        "pass": played["pass"],
        "score": played["score"],
        "round": played,
        "notes": "Recorded input replay. Stopped the ladder after this level's result.",
    }
    (OUT / (stem + ".json")).write_text(
        json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(
        stem,
        "pass",
        played["score"],
        "original",
        original["score"],
        "start",
        start,
        "end",
        end,
        "metrics",
        played["metrics"],
        flush=True,
    )


async def main():
    jobs = {
        f"{group}_L{level}": (group, level)
        for group, (_, levels) in RUNS.items()
        for level in levels
    }
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", nargs="*", help=", ".join(jobs))
    options = parser.parse_args()
    selected = (
        [jobs[name] for name in options.cases] if options.cases else list(jobs.values())
    )
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT / "browser").is_dir():
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(OUT / "browser"))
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
            try:
                for group, level in selected:
                    await record(browser, base, group, level)
            finally:
                await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
