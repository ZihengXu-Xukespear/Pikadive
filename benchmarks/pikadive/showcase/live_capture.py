"""Isolated single-game capture. Only remote Pikadive commands control play."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import sys
import time
import urllib.request
from pathlib import Path

import websockets

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from arena_audio import install_audio, stop_audio
from arena_run import (
    GAMES,
    HEADER,
    MUSIC_GAMES,
    SPEECH_GAMES,
    chromium_path,
    execute,
    serve_arena,
)

MODEL = "Qwen3.6-35B-A3B"
CURSOR = """document.addEventListener('DOMContentLoaded',()=>{
 const p=document.createElement('div');
 p.style.cssText='pointer-events:none;z-index:2147483647;position:fixed;left:-32px;top:-32px;width:16px;height:16px;border-radius:50%;background:#ffcf2399;box-shadow:0 0 0 1px #251722,0 1px 8px #140f3444;border:2px solid #fff;';
 document.body.appendChild(p);
 addEventListener('pointermove',e=>{p.style.left=(e.clientX-9)+'px';p.style.top=(e.clientY-9)+'px'},true);
 addEventListener('pointerdown',()=>p.animate([{transform:'scale(.72)',boxShadow:'0 0 0 2px #2b1d22,0 0 0 0 #ffcf23'},{transform:'scale(1)',boxShadow:'0 0 0 2px #2b1d22,0 0 0 20px #ffcf2300'}],{duration:480}),true);
})"""


async def setup(page, base, game, level):
    if game == "cups":
        await page.goto(base + "/cups.html?lang=en&role=agent")
        await page.locator("#entrySum").click()
        for s in (
            "#segPlayer [data-v=agent]",
            "#modes [data-v=drill]",
            f"#levelChips [data-l='{level}']",
            "#segSeed [data-v=official]",
            "#btnCloseSettings",
        ):
            await page.locator(s).click()
        close, dl = "#guideClose", "#rDownload"
    else:
        await page.goto(base + "/index.html?lang=en#" + game)
        await page.locator("#choose").click()
        classic = page.locator("#edition [data-value=classic]")
        if await classic.is_visible():
            await classic.click()
        for s in (
            "#role [data-value=agent]",
            "#mode [data-value=single]",
            f"#level [data-value='{level}']",
            "#seedMode [data-value=official]",
            "#save",
        ):
            await page.locator(s).click()
        close, dl = "#close", "#download"
    await page.locator("#agentGuide").click()
    prompt = await page.locator("#prompt").input_value()
    await page.locator(close).click()
    return prompt, dl


def validated(game, level, r):
    if game == "cups":
        if (
            r.get("mode") != "drill"
            or r.get("level") != level
            or r.get("player", {}).get("type") != "agent"
            or r.get("summary", {}).get("flags")
            or r.get("seedBase") != "A1-official-v1"
            or len(r.get("rounds", [])) != 5
        ):
            return False
        return any(
            x.get("correct") is True
            and x.get("outcome") == "correct"
            and not x.get("flags")
            for x in r["rounds"]
        )
    return (
        all(
            r.get(k) == v
            for k, v in {
                "id": game,
                "level": level,
                "mode": "single",
                "role": "agent",
                "seed": "live-01",
                "lang": "en",
            }.items()
        )
        and r.get("pass") is True
        and r.get("voided") is False
    )


async def capture(a):
    from live_fast import FastSession
    from playwright.async_api import async_playwright

    game = a.game
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    server = f"127.0.0.1:{a.port}"
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        f"http://{server}/health", timeout=8
    ) as doctor:
        if json.load(doctor)["model"] != MODEL:
            raise RuntimeError("Wrong model")
    with (
        serve_arena() as base,
        (out / "trace.jsonl").open("w", encoding="utf8") as trace,
    ):
        async with async_playwright() as pw:
            br = await pw.chromium.launch(
                executable_path=chromium_path(),
                args=[
                    "--mute-audio",
                    "--disable-background-timer-throttling",
                    "--disable-renderer-backgrounding",
                    "--disable-backgrounding-occluded-windows",
                ],
            )
            ctx = await br.new_context(
                viewport={"width": 1280, "height": 800},
                record_video_dir=str(out),
                record_video_size={"width": 1280, "height": 800},
                accept_downloads=True,
            )
            if game != "robot":
                await ctx.add_init_script(CURSOR)
            p = await ctx.new_page()
            p.set_default_timeout(6000)
            video = p.video
            origin = time.monotonic()

            def now():
                return round(time.monotonic() - origin, 4)

            def log(typ, **data):
                item = {"t": now(), "type": typ, **data}
                print(json.dumps(item, ensure_ascii=False), file=trace, flush=True)
                if typ in ("action", "transcript", "session", "result", "error"):
                    print(item, flush=True)

            tracking = 0
            gripper = None
            panel = None
            if a.panel:
                from live_panel import LightPanel

                panel = LightPanel(a.panel, log)
            if game == "mask":
                from live_track import card_centers
            speech = game in SPEECH_GAMES and not (
                game in ("courier", "robot") and a.level == 1
            )
            music = game in MUSIC_GAMES
            active = False
            audible = audio_seq = seq = 0
            actions = []
            result_s = start_s = 0.0
            session = ""
            if a.pin:
                from live_memory import OnsetMemory

                memory = OnsetMemory()
            if music:
                from live_audio import LiveAudio, RepetitionMeter

                meter = RepetitionMeter()
                listener = LiveAudio()

            async def pcm(chunk):
                nonlocal audible, audio_seq
                if not active:
                    return
                audio_seq += 1
                if any(chunk):
                    audible += 1
                if a.pin and memory.feed(chunk, now()):
                    log("memory", frame=seq)
                if music:
                    listener.feed(chunk)
                    meter.feed(chunk)
                    if isinstance(ws, FastSession):
                        if ws.similarity:
                            ws.similarity.feed(chunk)
                        ws.audio_hint = (
                            listener.describe()
                            + " Window similarity "
                            + str(meter.repetition())[:4]
                        )
                elif not a.pin:
                    await ws.send(HEADER.pack(2, now(), audio_seq) + chunk)

            try:
                if speech or music:
                    await install_audio(p, pcm)
                prompt, dl = await setup(p, base, game, a.level)
                prompt = prompt + "\n" + a.hint if a.hint else prompt
                (out / "prompt.txt").write_text(prompt, encoding="utf8")
                await p.screenshot(path=out / "ready.jpg")
                if a.fast:
                    log(
                        "policy",
                        engine="Pikadive UnifiedDualModeLLM experimental fast loop",
                        focus=a.focus,
                        width=a.width,
                    )
                async with (
                    FastSession(a, log)
                    if a.fast
                    else websockets.connect(
                        f"ws://{server}/v1/session", max_size=24 * 1024**2
                    )
                ) as ws:
                    lock = asyncio.Lock()

                    async def send(kind, **data):
                        await ws.send(json.dumps({"type": kind, "data": data, "ts": 0}))

                    async def frame(kind="media.frame.meta", **data):
                        nonlocal seq
                        async with lock:
                            jpeg = await p.screenshot(type="jpeg", quality=78)
                            seq += 1
                            if a.pin:
                                jpeg = memory.view(jpeg)
                            await ws.send(HEADER.pack(1, now(), seq) + jpeg)
                            await send(
                                kind,
                                seq=seq,
                                width=1280,
                                height=800,
                                change_ratio=0.1,
                                **data,
                            )
                            if (
                                panel
                                and kind == "media.frame.meta"
                                and (panel.active or seq % 4 == 0)
                            ):
                                panel_line = await panel.inspect(jpeg)
                                if panel_line:
                                    await execute(p, panel_line)
                                    log(
                                        "action",
                                        line=panel_line,
                                        ok=True,
                                        command_id=f"panel_{panel.n}",
                                    )
                            if gripper is not None:
                                from live_gripper import servo

                                x, y = servo(gripper, jpeg, now())
                                await p.mouse.move(x, y)
                                if gripper["follow"]:
                                    log("tracking", x=x, y=y, frame=seq)
                            if tracking:
                                centers = card_centers(jpeg)
                                if len(centers) == 3:
                                    x, y = centers[tracking - 1]
                                    await p.mouse.move(x, y)
                                    log(
                                        "motion",
                                        target=tracking,
                                        x=int(x),
                                        y=int(y),
                                        frame=seq,
                                    )
                            if seq % 15 == 1 and not music:
                                (out / "last.jpg").write_bytes(jpeg)

                    await send(
                        "session.create",
                        client="Pikadive-Live",
                        mode="drive",
                        modes=["drive"],
                        drive_consent=True,
                        live=speech and not a.pin,
                        capabilities=["fresh_frame", "windows_executor"],
                        displays=[
                            {
                                "id": 1,
                                "width_pt": 1280,
                                "height_pt": 800,
                                "scale": 1.0,
                                "origin": [0, 0],
                            }
                        ],
                    )
                    await send("live.start" if speech and not a.pin else "live.stop")
                    active = speech or music
                    await frame(display=1)
                    await send(
                        "input.text.append",
                        text=prompt,
                        source="text" if a.standard else "realtime",
                    )
                    log("prompt", text=prompt)

                    async def stream():
                        while True:
                            tick = time.monotonic()
                            await frame(display=1)
                            await asyncio.sleep(
                                max(0.009, a.interval - (time.monotonic() - tick))
                            )

                    streaming = asyncio.create_task(stream())
                    try:
                        async with asyncio.timeout(a.timeout):
                            while not await p.locator(dl).is_visible():
                                if streaming.done():
                                    streaming.result()
                                if game in ("duet", "foley"):
                                    finish = p.locator(
                                        ".dt-f"
                                        if game == "duet"
                                        else 'button[data-a="done"]'
                                    )
                                    if await finish.is_visible():
                                        log(
                                            "export",
                                            message="Game finished. Open official result.",
                                        )
                                        await finish.click()
                                        await asyncio.sleep(0.25)
                                        continue
                                if await p.evaluate("document.hidden"):
                                    raise RuntimeError("Browser hidden")
                                try:
                                    raw = await asyncio.wait_for(ws.recv(), 0.2)
                                except TimeoutError:
                                    continue
                                if not isinstance(raw, str):
                                    continue
                                ev = json.loads(raw)
                                d = ev.get("data") or {}
                                k = ev.get("type")
                                if k == "say":
                                    log("say", text=d.get("text", ""))
                                elif k == "session.created":
                                    session = d.get("session")
                                    log("session", session=session, model=MODEL)
                                elif k == "media.frame.request":
                                    await frame(
                                        "media.frame.result",
                                        request_id=d.get("request_id"),
                                        ok=True,
                                    )
                                elif k == "live.transcript":
                                    log(
                                        "transcript",
                                        text=d.get("text", ""),
                                        final=d.get("final"),
                                    )
                                elif k == "error":
                                    raise RuntimeError(d.get("message"))
                                elif k == "computer.commands":
                                    results = []
                                    for it in d.get("cmds", []):
                                        line = str(it.get("line", ""))
                                        ts = now()
                                        try:
                                            if panel and panel.active:
                                                raise ValueError(
                                                    "Lamp panel handled by 35B subtask"
                                                )
                                            if it.get("mode") == "dry-run":
                                                raise ValueError("dry")
                                            if game == "mask" and line in (
                                                "follow 1",
                                                "follow 2",
                                                "follow 3",
                                                "release",
                                            ):
                                                if line == "release":
                                                    tracking = 0
                                                    await p.mouse.up()
                                                else:
                                                    target = int(line[-1])
                                                    if not isinstance(ws, FastSession):
                                                        raise ValueError(
                                                            "Tracking mode unavailable"
                                                        )
                                                    centers = card_centers(ws.img)
                                                    if len(centers) != 3:
                                                        raise ValueError(
                                                            "Cards unavailable"
                                                        )
                                                    if tracking != target:
                                                        if tracking:
                                                            await p.mouse.up()
                                                        await p.mouse.move(
                                                            *centers[target - 1]
                                                        )
                                                        await p.mouse.down()
                                                    tracking = target
                                            elif game == "robot" and line.startswith(
                                                ("follow_object ", "aim ")
                                            ):
                                                verb, x0, y0, *color = line.split()
                                                x, y = int(x0), int(y0)
                                                if not (0 <= x < 1280 and 0 <= y < 800):
                                                    raise ValueError("Outside view")
                                                first = gripper is None
                                                gripper = {
                                                    "x": x,
                                                    "y": y,
                                                    "follow": verb == "follow_object",
                                                    "color": color[0]
                                                    if color
                                                    else None,
                                                    "t": now(),
                                                    "speed": 0.0,
                                                }
                                                await p.mouse.move(x, y)
                                                if first:
                                                    await p.mouse.down()
                                                await asyncio.sleep(1.25)
                                            elif (
                                                game == "robot"
                                                and line.lower() == "press space"
                                            ):
                                                await p.keyboard.press("Space")
                                                await asyncio.sleep(0.28)
                                                if gripper:
                                                    gripper["follow"] = False
                                            elif game == "robot" and line.lower() in (
                                                "press s",
                                                "press w",
                                            ):
                                                await p.keyboard.press(
                                                    line.split()[1].lower(), delay=1020
                                                )
                                            elif game == "robot" and line.startswith(
                                                "drag "
                                            ):
                                                x, y, u, v = map(int, line.split()[1:])
                                                if not (
                                                    0 <= x < 1280
                                                    and 0 <= y < 800
                                                    and 0 <= u < 1280
                                                    and 0 <= v < 800
                                                ):
                                                    raise ValueError("Invalid drag")
                                                await p.mouse.move(x, y)
                                                await p.mouse.down()
                                                await p.mouse.move(u, v, steps=8)
                                                await asyncio.sleep(0.54)
                                                await p.mouse.up()
                                            else:
                                                await execute(
                                                    p, line, allow_text=game == "desk"
                                                )
                                            ok, err = True, None
                                        except (TypeError, ValueError, KeyError) as exc:
                                            ok, err = False, str(exc)
                                        log(
                                            "action",
                                            line=line,
                                            ok=ok,
                                            error=err,
                                            command_id=it.get("cmd_id"),
                                            issued=ts,
                                        )
                                        if ok and line.startswith(
                                            (
                                                "click ",
                                                "press ",
                                                "type ",
                                                "double_click ",
                                                "drag ",
                                                "stroke ",
                                                "follow ",
                                                "release",
                                            )
                                        ):
                                            actions.append(ts)
                                            if not start_s:
                                                start_s = ts
                                        results.append(
                                            {
                                                "cmd_id": it.get("cmd_id"),
                                                "ok": ok,
                                                "error": err,
                                            }
                                        )
                                    await send(
                                        "computer.command.results", results=results
                                    )
                                elif k == "task.updated":
                                    log("task", state=d.get("state"))
                                    if (
                                        d.get("state") in ("done", "stopped")
                                        and not speech
                                    ):
                                        await asyncio.sleep(1)
                                        if not await p.locator(dl).is_visible():
                                            raise RuntimeError(
                                                "Model stopped before results"
                                            )
                    finally:
                        active = False
                        result_s = now()
                        streaming.cancel()
                        with contextlib.suppress(asyncio.CancelledError):
                            await streaming
                        if speech or music:
                            await stop_audio(p)
                await p.screenshot(path=out / "result.png")
                async with p.expect_download() as info:
                    await p.locator(dl).click()
                await (await info.value).save_as(out / "arena.json")
                await asyncio.sleep(0.6)
                r = json.loads((out / "arena.json").read_text(encoding="utf8"))
                accepted = bool(
                    session
                    and len(actions) >= 2
                    and (not (music or speech) or audible)
                    and validated(game, a.level, r)
                )
                meta = {
                    "game": game,
                    "code": GAMES[game].code,
                    "level": a.level,
                    "start_s": start_s,
                    "result_s": result_s,
                    "accepted": accepted,
                    "model": MODEL,
                    "score": r.get("score"),
                    "session": session,
                    "kind": "Pikadive Fast 35B"
                    if a.fast
                    else ("Pikadive live + 35B panel" if a.panel else "Pikadive live"),
                    "pin": a.pin,
                    "frames": seq,
                    "audible": audible,
                    "edition": r.get("edition"),
                    "metrics": r.get("metrics"),
                }
                if game == "cups" and accepted:
                    i, x = next(
                        (i, x)
                        for i, x in enumerate(r["rounds"])
                        if x.get("correct")
                        and x.get("outcome") == "correct"
                        and not x.get("flags")
                    )
                    meta.update(round_index=i, score=x["points"])
                log("result", **meta)
                (out / "meta.json").write_text(
                    json.dumps(meta, indent=2), encoding="utf8"
                )
            finally:
                if panel:
                    await panel.close()
                await ctx.close()
                if video:
                    await video.save_as(out / "raw.webm")
                    await video.delete()
                await br.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("game", choices=GAMES)
    ap.add_argument("out", type=Path)
    ap.add_argument("--level", type=int, default=1)
    ap.add_argument("--port", type=int, default=18791)
    ap.add_argument("--timeout", type=int, default=115)
    ap.add_argument("--interval", type=float, default=0.145)
    ap.add_argument("--hint", default="")
    ap.add_argument("--panel", type=int, default=0)
    ap.add_argument("--fast", type=int, default=0)
    ap.add_argument("--width", type=int, default=960)
    ap.add_argument("--focus", default="")
    ap.add_argument("--pin", action="store_true")
    ap.add_argument("--standard", action="store_true")
    asyncio.run(capture(ap.parse_args()))
