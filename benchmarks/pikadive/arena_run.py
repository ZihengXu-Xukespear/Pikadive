"""Run A1/A2 through Pikadive's loopback protocol in an isolated Chromium page.

Only setup UI and the final export are inspected. Model observations are JPEGs.
The browser's own mouse/keyboard never reach the host desktop.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import functools
import http.server
import json
import math
import os
from pathlib import Path
import re
import struct
import sys
import threading
import time
from urllib.parse import urlparse

import websockets
from arena_games import GAMES, MUSIC_GAMES, SPEECH_GAMES, setup, validate_export
from skydive_agent.actions.parser import parse_action_line

ROOT = Path(__file__).resolve().parents[2]
ARENA = ROOT / "skydive-arena"
WIDTH, HEIGHT = 1280, 800
HEADER = struct.Struct(">BdI")
KEYS = {"space": "Space", "enter": "Enter", "escape": "Escape",
        "left": "ArrowLeft", "right": "ArrowRight", "up": "ArrowUp",
        "down": "ArrowDown", "backspace": "Backspace", "tab": "Tab",
        "z": "z", "e": "e", **{str(i): str(i) for i in range(10)}}


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


@contextlib.contextmanager
def serve_arena():
    handler = functools.partial(QuietHandler, directory=str(ARENA))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def chromium_path():
    cache = Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
    choices = sorted(cache.glob("chromium_headless_shell-*/**/chrome-headless-shell.exe"))
    if not choices:
        choices = sorted(cache.glob("chromium-*/chrome-win*/chrome.exe"))
    return str(choices[-1]) if choices else None


def point(x, y):
    if not all(isinstance(v, (float, int)) and not isinstance(v, bool) for v in (x, y)):
        raise ValueError("Missing coordinates")
    if not all(math.isfinite(v) for v in (x, y)) or not (0 <= x < WIDTH and 0 <= y < HEIGHT):
        raise ValueError("Coordinates outside isolated page")
    x, y = int(x), int(y)
    if not (0 <= x < WIDTH and 0 <= y < HEIGHT):
        raise ValueError("Coordinates outside isolated page")
    return x, y


async def execute(page, line, *, allow_text=False):
    """Allow only page-local interaction. No shell, OS input or navigation."""
    # The shared parser clamps negative coordinates. Reject them before parsing.
    if re.search(r"(?<![\w.])-\d", line):
        raise ValueError("Negative coordinates")
    if line.lstrip().startswith("{"):
        obj = json.loads(line)
        verb = obj.get("verb")
        if verb == "stroke":
            line = "stroke " + " ".join(str(n) for p in obj.get("points", []) for n in p)
        elif verb in ("mouse_down", "mouse_up"):
            line = f"{verb} {obj['x']} {obj['y']}"
        else:
            raise ValueError("Unsupported extended action")
    cmd = parse_action_line(line)
    if cmd is None:
        raise ValueError("Unrecognized action")
    a, v = cmd.args, cmd.verb
    if v in ("done", "say", "noop", "wait"):
        if v == "wait":
            await asyncio.sleep(min(10, max(0, float(a.get("ms", 500)) / 1000)))
        return
    if v in ("click", "double_click", "right_click", "move"):
        x, y = point(a.get("x"), a.get("y"))
        if v == "move":
            await page.mouse.move(x, y)
        else:
            await page.mouse.click(x, y, button="right" if v == "right_click" else "left",
                                   click_count=2 if v == "double_click" else 1)
        return
    if v == "drag":
        p = point(a.get("x1"), a.get("y1"))
        q = point(a.get("x2"), a.get("y2"))
        await page.mouse.move(*p)
        await page.mouse.down()
        try:
            await page.mouse.move(*q, steps=12)
        finally:
            await page.mouse.up()
        return
    if v in ("mouse_down", "mouse_up"):
        p = point(a.get("x"), a.get("y"))
        await page.mouse.move(*p)
        if v == "mouse_down":
            await page.mouse.down()
        else:
            await page.mouse.up()
        return
    if v in ("stroke", "pen", "marker"):
        pts = a.get("points")
        if not pts:
            raise ValueError("Stroke has no points")
        coords = [point(*p) for p in pts]
        if len(coords) < 2 or len(coords) > 1000:
            raise ValueError("Invalid stroke length")
        await page.mouse.move(*coords[0])
        await page.mouse.down()
        try:
            for p in coords[1:]:
                await page.mouse.move(*p, steps=2)
        finally:
            await page.mouse.up()
        return
    if v == "type" and not allow_text:
        literal = str(a.get("text", ""))
        if not re.fullmatch("[0-9]", literal):
            raise ValueError("Only individual digit keys are supported here")
        await page.keyboard.type(literal)
        return
    if v == "type" and allow_text:
        text = str(a.get("text", ""))
        # An isolated spreadsheet accepts short literals and simple arithmetic.
        # Do not expose the system clipboard or arbitrary spreadsheet functions.
        if not 0 < len(text) <= 100 or not re.fullmatch(r"[A-Za-z0-9_.+% =,():$*/-]+", text):
            raise ValueError("Unsupported cell input")
        if text.lstrip().startswith("=") and not re.fullmatch(
                r"= *(?:SUM\([A-Z0-9$:, ]+\)|[A-Z0-9$. +*/-]+)", text, re.I):
            raise ValueError("Only simple spreadsheet formulas are supported")
        await page.keyboard.type(text)
        return
    if v in ("press", "hotkey"):
        key = str(a.get("key") or a.get("keys") or "").lower()
        if isinstance(a.get("keys"), list) and len(a["keys"]) == 1:
            key = str(a["keys"][0]).lower()
        # Allow isolated letter keys for keyboard-controlled interfaces.
        # No navigation shortcuts or chords are forwarded to the host.
        if key not in KEYS and not re.fullmatch("[a-z]", key):
            raise ValueError("Key outside game allowlist")
        await page.keyboard.press(KEYS.get(key, key))
        return
    raise ValueError(f"Action {v} is outside the page allowlist")


async def run(args):
    from playwright.async_api import async_playwright

    parsed = urlparse(args.url)
    if parsed.scheme != "ws" or parsed.hostname not in ("127.0.0.1", "localhost") or parsed.path != "/v1/session":
        raise ValueError("Use a loopback ws:// URL ending in /v1/session")
    args.output.mkdir(parents=True, exist_ok=True)
    with serve_arena() as base:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True,
                executable_path=args.chromium or chromium_path(),
                args=["--mute-audio", "--disable-background-timer-throttling",
                      "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows"],
            )
            transition_guard = None
            try:
                if args.guard and not args.check:
                    sys.path.insert(0, str(ROOT / "windows"))
                    from rt_guard import TransitionGuard
                    transition_guard = TransitionGuard()
                    print("Transition guard ready:",await transition_guard.start(),flush=True)
                context = await browser.new_context(viewport={"width": WIDTH, "height": HEIGHT},
                                                    device_scale_factor=1, accept_downloads=True)
                page = await context.new_page()
                speech = args.game in SPEECH_GAMES and not args.check
                audio_seq = audio_samples = audible = 0
                audio_active = False

                async def on_pcm(chunk: bytes) -> None:
                    nonlocal audio_seq, audio_samples, audible
                    if not audio_active:
                        return
                    audio_seq += 1
                    audio_samples += len(chunk) // 2
                    if any(chunk):
                        audible += 1
                    await ws.send(HEADER.pack(2, time.monotonic() - start, audio_seq) + chunk)

                if speech:
                    from arena_audio import install_audio, stop_audio
                    await install_audio(page, on_pcm)
                prompt, download_selector = await setup(page, base, args.game)
                if not prompt or await page.evaluate("document.hidden"):
                    raise RuntimeError("Arena setup failed or page is hidden")
                if args.check:
                    # No backend connection, game actions or score collection.
                    await page.screenshot(path=str(args.output / (args.game + "-setup.png")))
                    print(f"Setup OK: {args.game}; prompt {len(prompt)} chars; page visible")
                    return
                async with websockets.connect(args.url, max_size=24 * 1024 * 1024) as ws:
                    start = time.monotonic()
                    seq = 0
                    latest_jpeg = b""
                    started_capture = time.monotonic()
                    lock = asyncio.Lock()

                    async def send(kind, data):
                        await ws.send(json.dumps({"type": kind, "data": data, "ts": 0}))

                    async def frame(kind, **data):
                        nonlocal seq, started_capture, latest_jpeg
                        requested_at = time.monotonic()
                        async with lock:
                            if kind == "media.frame.result" and started_capture >= requested_at and seq:
                                await send(kind, {**data, "seq": seq, "width": WIDTH, "height": HEIGHT})
                                return
                            started_capture = time.monotonic()
                            jpeg = await page.screenshot(type="jpeg", quality=75, timeout=5000)
                            latest_jpeg = jpeg
                            seq += 1
                            await ws.send(HEADER.pack(1, time.monotonic() - start, seq) + jpeg)
                            await send(kind, {**data, "seq": seq, "width": WIDTH, "height": HEIGHT,
                                              "change_ratio": 0.1})

                    await send("session.create", {"client": "Pikadive-Arena", "mode": "drive",
                               "modes": ["drive"], "drive_consent": True, "live": speech,
                               "capabilities": ["fresh_frame", "windows_executor"], "displays": [
                                   {"id": 1, "width_pt": WIDTH, "height_pt": HEIGHT,
                                    "scale": 1.0, "origin": [0, 0]}]})
                    await send("live.start" if speech else "live.stop", {})
                    audio_active = speech
                    await frame("media.frame.meta", display=1)

                    await send("input.text.append", {"text": prompt, "source": "realtime" if args.realtime else "text"})
                    print(f"Agent prompt: {prompt}", flush=True)
                    print(f"Started {args.game}, official ladder, English, isolated headless Chromium", flush=True)

                    review = False

                    async def stream():
                        while True:
                            if review or not args.realtime:
                                await asyncio.sleep(.25 if review else args.interval)
                            tick = time.monotonic()
                            await frame("media.frame.meta", display=1)
                            if args.realtime and not review:
                                await asyncio.sleep(max(.005, args.interval - (time.monotonic() - tick)))

                    streaming = asyncio.create_task(stream())
                    try:
                        async with asyncio.timeout(args.timeout):
                            while not await page.locator(download_selector).is_visible():
                                try:
                                    raw = await asyncio.wait_for(ws.recv(), timeout=.35)
                                except asyncio.TimeoutError:
                                    if streaming.done():
                                        streaming.result()
                                    continue
                                if streaming.done():
                                    streaming.result()
                                if not isinstance(raw, str):
                                    continue
                                event = json.loads(raw)
                                data = event.get("data") or {}
                                kind = event.get("type")
                                if kind == "session.created":
                                    print("Session", data.get("session"), flush=True)
                                elif kind == "task.updated" and data.get("state") == "active" and data.get("review") is True:
                                    if not review:
                                        print("Review policy acknowledged by server", flush=True)
                                    review = True
                                elif kind == "live.transcript":
                                    print(f"+{time.monotonic()-start:.2f}s voice final={data.get('final')} {data.get('text','')[:200]}", flush=True)
                                elif kind == "media.frame.request":
                                    await frame("media.frame.result", request_id=data.get("request_id"), ok=True)
                                elif kind == "computer.commands":
                                    results = []
                                    for item in data.get("cmds") or []:
                                        line = str(item.get("line", ""))
                                        try:
                                            if item.get("mode") == "dry-run":
                                                raise ValueError("Dry run")
                                            if transition_guard is not None and not review:
                                                cmd = parse_action_line(line)
                                                if cmd and cmd.verb in ("click", "double_click") and await transition_guard.blocked(
                                                    latest_jpeg, int(cmd.args["x"]), int(cmd.args["y"])
                                                ):
                                                    print(f"+{time.monotonic()-start:.2f}s transition withheld", flush=True)
                                                    raise ValueError("automatic_transition")
                                            await execute(page, line, allow_text=args.game == "desk")
                                            ok, error = True, None
                                        except (ValueError, TypeError, KeyError) as exc:
                                            ok, error = False, str(exc)
                                        print(f"+{time.monotonic()-start:.2f}s {line[:120]} accepted={ok}", flush=True)
                                        results.append({"cmd_id": item.get("cmd_id"), "ok": ok, "error": error})
                                    await send("computer.command.results", {"results": results})
                                elif kind == "error":
                                    raise RuntimeError(str(data.get("message", "Backend error")))
                                elif kind == "task.updated" and data.get("state") in ("done","stopped"):
                                    print(f"Task {data.get('state')} at {time.monotonic()-start:.1f}s. Waiting for official result.", flush=True)
                                if await page.evaluate("document.hidden"):
                                    raise RuntimeError("Page became hidden. Discard this run.")
                    finally:
                        audio_active = False
                        if speech:
                            await stop_audio(page)
                            print(f"Audio: {audio_samples} samples, {audible}/{audio_seq} nonzero packets", flush=True)
                        streaming.cancel()
                        with contextlib.suppress(asyncio.CancelledError):
                            await streaming
                    # Official UI export is read only after the game has finished.
                    async with page.expect_download() as info:
                        await page.locator(download_selector).click()
                    download = await info.value
                    target = args.output / f"{args.game}-{time.time_ns()}.json"
                    await download.save_as(str(target))
                    print(f"Frames: {seq}. Duration: {time.monotonic()-start:.2f}s", flush=True)
                    report = json.loads(target.read_text(encoding="utf-8"))
                    if speech and not audible:
                        raise RuntimeError("No browser audio reached this speech task")
                    print("Validated", validate_export(args.game, report), flush=True)
                    print(f"Official export saved: {target.name}; top-level fields: {list(report)}", flush=True)
            finally:
                if transition_guard is not None:
                    await transition_guard.close()
                await browser.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--game", choices=sorted(GAMES), required=True)
    p.add_argument("--url", default="ws://127.0.0.1:18790/v1/session")
    p.add_argument("--output", type=Path, default=ROOT / "benchmarks" / "pikadive" / "results")
    p.add_argument("--chromium", help="Path to Chromium executable")
    p.add_argument("--interval", type=float, default=0.25, help="Screen sampling interval in seconds")
    p.add_argument("--timeout", type=float, default=600)
    p.add_argument("--check", action="store_true", help="Check isolated setup without connecting to Pikadive")
    p.add_argument("--guard", action="store_true", help="Use the Windows client countdown protection")
    p.add_argument("--realtime", action="store_true", help="Use the opt-in real-time runtime and deadline-based polling")
    args = p.parse_args()
    if args.game in MUSIC_GAMES and not args.check:
        p.error("Audio melody tasks are not supported by this speech-only adapter")
    if args.interval < 0.065:
        p.error("--interval must be at least 0.065 seconds")
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
