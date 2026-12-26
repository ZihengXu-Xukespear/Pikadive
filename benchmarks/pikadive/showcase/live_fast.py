"""Experimental single-frame Pikadive mode. Every action comes from the fast head.

Reusable loop for the isolated browser bridge. Only the latest screenshot, optional
memory images and recent ASR text are visible. No access to the browser or score.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import re
import time
from collections import deque

import numpy as np
import websockets
from arena_run import HEADER
from PIL import Image


def encoded(blob):
    return base64.b64encode(blob).decode("ascii")


def resized(jpeg, width):
    if width >= 1280:
        return jpeg
    im = Image.open(io.BytesIO(jpeg))
    im.thumbnail((width, round(width * 800 / 1280)))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=88)
    return buf.getvalue()


def decode_batch(text):
    """Expand only an explicit single-cell command, never infer missing values."""
    match = re.fullmatch(
        r'(?i)(?:fill|write|click)\s+(\d+)\s+(\d+)\s+(?:type\s+)?["\']?([0-9]{1,9})["\']?(?:\s+press\s+enter)?[. ]*',
        text.strip(),
    )
    if match and (
        text.lower().startswith(("fill ", "write "))
        or text.lower().endswith("press enter")
    ):
        x, y, value = match.groups()
        point = decode_action(f"click {x} {y}")
        if point:
            return [point, "type " + value, "press enter"]
    line = decode_action(text)
    return [line] if line else []


def decode_action(text):
    line = text.strip().replace("`", "").splitlines()[0].strip() if text.strip() else ""
    line = line.strip("<> .").replace("(", " ").replace(")", " ").replace(",", " ")
    line = " ".join(line.split())
    if not line:
        return ""
    verb, *args = line.split()
    verb = verb.lower()
    if verb in ("click", "mouse_down", "mouse_up", "move", "drag") and len(args) == (
        4 if verb == "drag" else 2
    ):
        xy = [float(v) for v in args]
        if not all(0 <= x <= 1000 for x in xy):
            return ""
        coords = [
            str(min(sz - 1, round(x * sz / 1000)))
            for x, sz in zip(xy, (1280, 800, 1280, 800))
        ]
        return verb + " " + " ".join(coords)
    if verb in ("press", "type") and args:
        return verb + " " + " ".join(args)
    return ""


class FastSession:
    def __init__(self, args, log):
        self.a = args
        self.log = log
        self.tasks = []
        self.events = asyncio.Queue()
        self.results = asyncio.Queue()
        self.voice = asyncio.Queue()
        self.img = b""
        self.seq = 0
        self.history = deque(maxlen=9)
        self.recent = deque(maxlen=12)
        self.speech = deque(maxlen=7)
        self.audio_hint = ""
        self.memory = []
        self.mouse = "up"
        self.voice_enabled = False
        self.last_final = ""
        self.target = None
        if args.game == "duet":
            from live_target import TargetView

            self.target = TargetView()
        self.similarity = None
        if args.game == "chorus":
            from live_similarity import WindowSimilarity

            self.similarity = WindowSimilarity()
        self.started = False

    async def __aenter__(self):
        self.url = f"ws://127.0.0.1:{self.a.fast}/fast"
        self.ws = await websockets.connect(self.url, open_timeout=10)
        first = json.loads(await self.ws.recv())
        if first["model"] != "Qwen3.6-35B-A3B":
            raise RuntimeError("Unexpected model")
        self.emit("session.created", **first)
        return self

    async def __aexit__(self, *exc):
        for t in self.tasks:
            t.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        await self.ws.close()

    def emit(self, k, **data):
        self.events.put_nowait(json.dumps({"type": k, "data": data}))

    async def send(self, raw):
        if isinstance(raw, bytes):
            k, _ts, num = HEADER.unpack(raw[: HEADER.size])
            if k == 1:
                self.img = raw[HEADER.size :]
                if self.a.game == "foley":
                    self.history.append(self.img)
                self.seq = num
            elif k == 2 and self.voice_enabled:
                self.voice.put_nowait(raw[HEADER.size :])
            return
        ob = json.loads(raw)
        k = ob["type"]
        if k == "input.text.append":
            self.tasks.append(asyncio.create_task(self.decide(ob["data"]["text"])))
        elif k == "live.start":
            self.voice_enabled = True
            self.tasks.append(asyncio.create_task(self.listen()))
        elif k == "computer.command.results":
            self.results.put_nowait(ob["data"]["results"][0])

    async def recv(self):
        for task in self.tasks:
            if task.done():
                task.result()
        return await self.events.get()

    async def listen(self):
        from skydive_agent.api.skydive_session import resample_pcm16

        async with websockets.connect(self.url) as conn:
            await conn.recv()
            buf = bytearray()
            lastvoice = 0
            prev = ""
            next_at = 0
            while True:
                part = await self.voice.get()
                raw = np.frombuffer(part, dtype="<i2").astype(np.float32)
                loud = np.max(np.abs(raw)) > 420
                if not buf and not loud:
                    continue
                buf.extend(part)
                if loud:
                    lastvoice = len(buf)
                ended = len(buf) - lastvoice > 10560 or len(buf) > 460800
                if not ended and len(buf) < next_at + 19500:
                    continue
                next_at = len(buf)
                wave = resample_pcm16(bytes(buf), 24000, 16000)
                await conn.send(json.dumps({"kind": "speech", "pcm": encoded(wave)}))
                text = json.loads(await conn.recv())["text"].strip()
                if text and (text != prev or ended):
                    if prev and self.speech:
                        self.speech.pop()
                    self.speech.append(text)
                    prev = text
                    self.emit("live.transcript", text=text, final=ended)
                if ended:
                    self.last_final = prev or self.last_final
                    buf = bytearray()
                    prev = ""
                    lastvoice = next_at = 0

    async def decide(self, goal):
        policy = (
            """You control a game in real time. Reply ONLY with one executable line per screen, no explanations. Coordinates are normalized from 0 to 1000 on each axis. Use click X Y, drag X Y X Y, move X Y, mouse_down X Y, mouse_up X Y, press KEY, type TEXT, wait, or remember. remember pins the current screen for later reference. The LAST image is the current screen. Earlier images, if any, are your memories. Do not keep pinning. Work promptly. Sound is on, do NOT touch the top navigation, settings, sound control or exit. Do NOT click retry.\n"""
            + goal
        )
        if self.a.game == "desk":
            policy += "\nUse the atomic command cell ADDRESS NUMBER to fill one spreadsheet cell. Use its column LETTER and row NUMBER (no coordinates for cells). This clicks, types and presses Enter to commit it. Only output one command. Use click to Start or Submit."
        prior = 0
        clicked_play = False
        sent_cue = False
        last_press = -99.0
        selected_speech = ""
        is_cue = False
        lamp_list = []
        i = 0
        began = time.monotonic()
        while True:
            while self.seq == prior:
                await asyncio.sleep(0.01)
            prior = self.seq
            i += 1
            jpeg = self.img
            t0 = time.monotonic()
            now = f"{t0 - began:.2f}"
            status = (
                f"t={now} seconds. Mouse {self.mouse}. Recent commands (time,action): "
                + str(list(self.recent))
            )
            if self.speech:
                status += "\nSpeech in chronological order: " + " | ".join(self.speech)
            if self.audio_hint:
                status += "\nRealtime sound: " + self.audio_hint
            status += "\n" + self.a.focus + "\nNext action?"
            lamp_list = []
            if self.a.game == "festival":
                from live_lights import circles

                measured = circles(jpeg)
                samples = sorted((x, y, c) for x, y, r, c in measured if 12 <= r <= 25)
                bulbs = sorted((x, y, c) for x, y, r, c in measured if 31 <= r <= 53)
                if len(samples) == len(bulbs) and len(bulbs) >= 3:
                    lamp_list = bulbs
                    status = (
                        "Compare these ordered rows. Target colors, left to right: "
                        + str([pt[2] for pt in samples])
                        + ". Current row from left: "
                        + str([pt[2] for pt in bulbs])
                        + ". Select the index (counting from 1) of ONE lamp to cycle if different from the target in that position. Return 0 if identical. Return a single digit only."
                    )
                elif len(samples) >= 1 or len(bulbs) >= 1:
                    status += (
                        "\nChoose the next action in the CURRENT (last) picture only."
                    )
            if self.a.game == "mask":
                from live_track import card_centers

                if len(card_centers(jpeg)) == 3:
                    if not self.last_final or self.last_final == selected_speech:
                        continue
                    status = (
                        "Read the requested field in the top banner. Output ONLY its matching visible row number (1, 2 or 3), or 0 for show everything. The cursor will follow that selection until you change it. Ignore previous commands. Latest speech: "
                        + (self.speech[-1] if self.speech else "")
                    )
                else:
                    status = "Click the CENTER of the golden Start button (normalized x,y 0-1000)."
            if self.a.game == "foley":
                pixels = np.array(
                    Image.open(io.BytesIO(jpeg)).convert("RGB"), dtype=np.int16
                )
                r, g, b = pixels[150:234, 415:865, :].transpose(2, 0, 1)
                green = int(np.sum((g - r > 38) & (g > 145) & (b - r > 22)))
                if np.mean(pixels[435:490, 578:696, 0] > 180) > 0.43:
                    clicked_play = False
                # The same illuminated banner can last for many incoming frames.
                is_cue = (
                    green > 380
                    and pixels[280:500, 80:800, 0].mean()
                    > pixels[280:500, 80:800, 2].mean()
                )
                if not is_cue:
                    sent_cue = False
                if is_cue and not sent_cue and t0 - last_press > 1.7:
                    status = "Two views of one action, above then below. Choose one digit ONLY. Jumping cat or upward arrows: 1. Flowerpot, plant or pieces of broken pot near the cat or falling from above: 2. Radiating sound lines or white curved sound waves beside mouth: 3."
                elif (
                    (
                        clicked_play
                        and pixels[280:500, 80:800, 0].mean()
                        > pixels[280:500, 80:800, 2].mean() + 10
                        and t0 - began < 34
                    )
                    or clicked_play
                    and t0 - last_press < 3.0
                ):
                    continue
                elif clicked_play:
                    status = "If the film is playing reply wait. If the final card is visible click Results to finish. Do not click any pads. If the game is still waiting for its initial play triangle, click that triangle."
                else:
                    status = "Click the center of Start or the play triangle if visible, using normalized 0 to 1000 coordinates. Return click X Y."
            shots = [*self.memory, resized(jpeg, self.a.width)]
            directive = policy
            if self.a.game == "foley":
                directive = policy
                if is_cue and not sent_cue:
                    directive = "You label live frames of a silent film with a numeric command. Respond ONLY with one of 1, 2, 3, 0."
                    prev = Image.open(io.BytesIO(self.history[0])).crop(
                        (160, 150, 1060, 620)
                    )
                    curr = Image.open(io.BytesIO(jpeg)).crop((160, 150, 1060, 620))
                    duo = Image.new("RGB", (900, 940))
                    duo.paste(prev)
                    duo.paste(curr, (0, 470))
                    buf = io.BytesIO()
                    duo.save(buf, format="JPEG", quality=90)
                    shots = [buf.getvalue()]
            target = None
            if self.target is not None and self.started:
                target = self.target.sample(jpeg)
                if target is not None:
                    directive = "You operate a live keyboard. Output only the single printed letter to press, lowercase. Nothing else."
                    status = "Which letter is printed on this active control? Output a single character."
                    shots = [target]
                elif self.target.playing:
                    continue
                else:
                    status = "Click the play triangle to begin if visible, or the Done button to finish. Click Start if still on start screen. No other actions. Normalized click X Y."
            robot_view = None
            if self.a.game == "robot" and self.started:
                import live_gripper

                robot_view = live_gripper.analyze(jpeg)
                if robot_view is not None:
                    if not robot_view["objects"]:
                        continue
                    directive = "Control the gripper. Return a complete short sequence of single-character commands to pick and place ONE visible block. No prose. Use only 1 2 3 S W G A B C X. Include the target number first. Separate commands with spaces."
                    status = (
                        live_gripper.robot_state(robot_view, []).split(
                            "Recent commands"
                        )[0]
                        + " The gripper starts open above the belt. Read the rules for the block color. Choose a target number, follow it and perform the entire pick, transport and release sequence, including final lift, in ONE line."
                    )
                    shots = [live_gripper.feedback(jpeg)]
                    status = (
                        "Read the color-to-bin rules on the screen carefully. " + status
                    )
                    status += (
                        " Target colors: "
                        + str(
                            [
                                (i + 1, obj["color"])
                                for i, obj in enumerate(robot_view["objects"])
                            ]
                        )
                        + " . Carry the object to the bin labeled with its color, never assume the first bin."
                    )
                    self.log("geometry", serial=i, visible=robot_view)
            if self.similarity and self.started:
                match = self.similarity.update(jpeg)
                if match is None:
                    continue
                status = f"The last indicator is on. Current vs first audio window: {match}. 0.50 is unrelated and 1.0 is identical. Similarity is noisy even on repeated phrases. Strong overall agreement with all parts substantially above chance means a match. Should you trigger fireworks? Return 1 for yes or 0 for skip."
                directive = "You play a listening game. Fire when the live sound resembles the reference, including variations in dynamics and timing. Skip a different ending. Reply only 1 or 0."
                shots = []
                self.log("audio-comparison", serial=i, summary=match)
            if lamp_list:
                directive = "You control a light panel. Return only a digit from 0 through 6, no words."
                shots = []
            await self.ws.send(
                json.dumps(
                    {
                        "prompt": directive,
                        "state": status,
                        "images": [encoded(x) for x in shots],
                        "serial": i,
                    }
                )
            )
            resp = json.loads(await self.ws.recv())
            raw = resp["text"].strip()
            dt = round(1000 * (time.monotonic() - t0))
            self.log(
                "decision",
                serial=i,
                frame=prior,
                answer=raw,
                remote_ms=resp["ms"],
                latency_ms=dt,
            )
            if raw.lower().startswith("remember"):
                self.memory = (self.memory + [resized(jpeg, 560)])[-3:]
                self.recent.append((now, "remember"))
                continue
            if target is not None:
                lines = (
                    ["press " + raw.lower()] if re.fullmatch(r"[A-Za-z]", raw) else []
                )
            elif robot_view is not None:
                codes = "".join(raw.upper().split())
                if not re.fullmatch("[123][SGWABC]{2,12}", codes):
                    continue
                lines = [
                    line
                    for code in codes
                    for line in live_gripper.command(code, robot_view)
                ]
            elif self.similarity and self.started:
                lines = ["press space"] if raw in ("1", "press space") else []
            elif lamp_list:
                n = int(raw) if raw.isdigit() else 0
                if 1 <= n <= len(lamp_list):
                    x, y, _color = lamp_list[n - 1]
                    lines = [f"click {x} {y}"]
                else:
                    lines = []
                self.log("view", serial=i, state=status)
            elif self.a.game == "foley":
                key = re.fullmatch(r"(?i)(?:press *)?([123])", raw)
                if is_cue and key and not sent_cue:
                    lines = ["press " + key.group(1)]
                    sent_cue = True
                    last_press = t0
                elif raw.lower().startswith("click") and (
                    not clicked_play or t0 - last_press > 3
                ):
                    lines = decode_batch(raw)
                    if (
                        lines
                        and self.started
                        and int(lines[0].split()[-1]) < int(pixels.shape[0] * 0.68)
                    ):
                        clicked_play = True
                else:
                    lines = []
            elif self.a.game == "mask" and (
                selected := re.fullmatch(r"(?i)(?:follow\s*)?0?([0123])|release", raw)
            ):
                index = selected.group(1)
                selected_speech = self.last_final
                lines = ["follow " + index if index and index != "0" else "release"]
            elif self.a.game == "desk":
                from live_grid import cell_commands

                lines = cell_commands(raw, jpeg) or decode_batch(raw)
            else:
                lines = decode_batch(raw)
            if not lines:
                if not self.recent or self.recent[-1][-1] != "wait":
                    self.recent.append((now, "wait"))
                continue
            for j, line in enumerate(lines):
                self.emit(
                    "computer.commands",
                    cmds=[{"line": line, "cmd_id": f"fast_{i:05}_{j}"}],
                )
                result = await asyncio.wait_for(self.results.get(), timeout=6)
                if not result["ok"]:
                    break
            if result["ok"]:
                if not self.started:
                    await asyncio.sleep(0.4)
                self.started = True
                if line.startswith("mouse_"):
                    self.mouse = line.split()[0][6:]
            self.recent.append(
                (now, raw[:96] if result["ok"] else "rejected " + raw[:80])
            )
            prior = self.seq
