"""Conservative local OCR guard for clicks during automatic transitions."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
from pathlib import Path
from typing import Any

_COUNTDOWN = re.compile(
    r"(?:star[tsingdg]+|beg(?:in|ins|inning)|continu(?:e|es|ing)|advanc(?:e|es|ing)|"
    r"resum(?:e|es|ing)|next(?:level|round|game|stage)?|"
    r"auto(?:matically)?(?:start(?:s|ing)?|continu(?:e|es|ing)|advance|proceed|next))"
    r"in\d{1,3}(?:seconds?|secs?|s)\b|"
    r"倒计时\d{1,3}秒|\d{1,3}秒后(?:自动)?(?:开始|继续|进入|前往)|"
    r"(?:将在|将于)\d{1,3}秒(?:后)?(?:开始|继续|进入|前往)"
)
_TERMINAL = re.compile(r"finish|end|exit|quit|cancel|stop|close|skip|结束|退出|取消|终止|停止|关闭|跳过|完成")


def _normalized(text: str) -> str:
    return re.sub(r"[^a-z0-9\u3400-\u9fff]+", "", text.casefold())


def _lines(result: dict[str, Any]):
    """Yield normalized line text with one bounding rectangle per character."""
    for line in result.get("lines", []):
        text, bounds = "", []
        for word in line.get("words", []):
            try:
                box = tuple(float(word[k]) for k in ("x", "y", "w", "h"))
                token = _normalized(str(word["t"]))
            except (KeyError, TypeError, ValueError):
                continue
            text += token
            bounds.extend([box] * len(token))
        if text:
            yield text, bounds


def _box(bounds: list[tuple[float, ...]], start: int, end: int) -> tuple[float, float, float, float]:
    spans = bounds[start:end]
    left, top = min(b[0] for b in spans), min(b[1] for b in spans)
    right, bottom = max(b[0] + b[2] for b in spans), max(b[1] + b[3] for b in spans)
    return left, top, right, bottom


def _near_target(box: tuple[float, float, float, float], x: int, y: int) -> bool:
    left, top, right, bottom = box
    # Allow a small button border around the recognized label.
    margin = min(20.0, max(16.0, (bottom - top) * 1.8))
    return left - margin <= x <= right + margin and top - margin <= y <= bottom + margin


def should_block(results: list[dict[str, Any]], x: int, y: int) -> bool:
    """Require both a nearby countdown and a terminal label at the click."""
    for result in results:
        countdowns, targets = [], []
        for text, bounds in _lines(result):
            for match in _COUNTDOWN.finditer(text):
                countdowns.append(_box(bounds, *match.span()))
            # Preserve English word boundaries while tolerating OCR-inserted
            # spaces in Chinese and labels. Matching normalized text also
            # accepts a label such as "Finish now".
            for match in _TERMINAL.finditer(text):
                start, end = match.span()
                if match.group().isascii():
                    # A terminal label must begin and end on OCR word
                    # boundaries, so words such as "weekend" do not match.
                    if start and bounds[start - 1] == bounds[start]:
                        continue
                    if end < len(bounds) and bounds[end - 1] == bounds[end]:
                        continue
                    suffix = re.match(r"(?:now|early|immediately|session|task|game|round|run)", text[end:])
                    if suffix:
                        last = end + suffix.end()
                        if last == len(bounds) or bounds[last - 1] != bounds[last]:
                            end = last
                box = _box(bounds, start, end)
                if box[2] - box[0] <= 240 and _near_target(box, x, y):
                    targets.append(box)
        for target in targets:
            tx, ty = (target[0] + target[2]) / 2, (target[1] + target[3]) / 2
            for count in countdowns:
                cx, cy = (count[0] + count[2]) / 2, (count[1] + count[3]) / 2
                # Restrict evidence to the same local area of the image.
                if abs(tx - cx) <= 420 and abs(ty - cy) <= 140:
                    return True
    return False


class TransitionGuard:
    """Run the Windows OCR engine in a persistent hidden PowerShell process.

    Startup and recognition failures allow the original action to proceed.
    No screenshot is written to disk. Call close when the session ends.
    """

    def __init__(self, timeout: float = 2.0) -> None:
        self.timeout = timeout
        self._proc: asyncio.subprocess.Process | None = None
        self._lock = asyncio.Lock()

    async def start(self) -> bool:
        if self._proc is not None and self._proc.returncode is None:
            return True
        if os.name != "nt":
            return False
        try:
            self._proc = await asyncio.create_subprocess_exec(
                "powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive",
                "-ExecutionPolicy", "Bypass", "-File", str(Path(__file__).with_suffix(".ps1")),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, creationflags=0x08000000,
                limit=2**20)
            assert self._proc.stdout is not None
            ready = await asyncio.wait_for(self._proc.stdout.readline(), timeout=10)
            if ready.strip() == b"READY":
                return True
        except (OSError, RuntimeError, asyncio.TimeoutError):
            pass
        await self.close()
        return False

    async def blocked(self, jpeg: bytes, x: int, y: int) -> bool:
        if not jpeg or self._proc is None or self._proc.returncode is not None:
            return False
        async with self._lock:
            proc = self._proc
            if proc is None or proc.stdin is None or proc.stdout is None:
                return False
            try:
                proc.stdin.write(base64.b64encode(jpeg) + b"\n")
                await asyncio.wait_for(proc.stdin.drain(), self.timeout)
                line = await asyncio.wait_for(proc.stdout.readline(), self.timeout)
                result = json.loads(line)
                return should_block(result.get("results", []), x, y)
            except (OSError, ValueError, asyncio.TimeoutError):
                # Discard the worker after a timeout so a late reply cannot
                # be mistaken for the next screenshot.
                await self.close()
                return False
            except asyncio.CancelledError:
                await asyncio.shield(self.close())
                raise

    async def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        if proc.stdin is not None:
            proc.stdin.close()
        if proc.returncode is None:
            try:
                await asyncio.wait_for(proc.wait(), .5)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
