"""Silent input demos. No audio source, score export, or key sequence is recorded.

Only the visible page is sampled. During E1, lane positions are discarded in
memory before any frame reaches the video encoder. Never use for benchmarks.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

BENCH = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BENCH.parents[1]), str(BENCH)]
from arena_run import chromium_path, serve_arena

OUT = BENCH.parents[2] / ".omx" / "showcase" / "extra"
FPS = 20
MUTE = """
for (const Source of [AudioBufferSourceNode,OscillatorNode,ConstantSourceNode]) {
    for (const method of ['start','stop'])
        Object.defineProperty(Source.prototype, method, {value() {}, configurable:false});
}
HTMLMediaElement.prototype.play = function() { this.muted=true; return Promise.resolve() };
"""


def font(px):
    return ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", px)


def label(draw, text, x, y, face, colour="#fff8f4"):
    draw.text((x, y), text, font=face, anchor="mm", fill=colour)


def visible_result(text):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    at = next(
        i for i, s in enumerate(lines) if re.fullmatch(r"[0-9,]+\s*/\s*1,?000", s)
    )
    score = int(lines[at].split("/")[0].replace(",", "").strip())
    metrics = {}
    for i in range(at + 1, len(lines) - 1, 2):
        if "best" in lines[i].lower() or lines[i] in ("Back", "Retry"):
            break
        if re.fullmatch(r"[\w% .±+–—−·/:(),-]+", lines[i + 1]):
            metrics[lines[i]] = lines[i + 1]
    verdict = lines[at - 1]
    print("Visible judgment:", verdict, score, metrics, flush=True)
    return {
        "level": 1,
        "score": score,
        "metrics": metrics,
        "pass": verdict.lower()
        in ("passed", "pass", "level cleared", "cleared", "great!", "success"),
        "voided": "void" in verdict.lower(),
        "events": [],
    }


class SilentVideo:
    def __init__(self, path):
        self.pipe = subprocess.Popen(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "-s",
                "1280x800",
                "-r",
                str(FPS),
                "-i",
                "pipe:0",
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-threads",
                "3",
                "-crf",
                "16",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(path),
            ],
            stdin=subprocess.PIPE,
        )
        self.n = 0

    def put(self, frame, t):
        target = round(t * FPS) + 1
        if self.n < target:
            buf = frame.tobytes()
            while self.n < target:
                if self.pipe.stdin is None:
                    raise RuntimeError("Encoder pipe is closed")
                self.pipe.stdin.write(buf)
                self.n += 1

    def close(self):
        if self.pipe.stdin is not None:
            self.pipe.stdin.close()
        if self.pipe.wait() or not self.n:
            raise RuntimeError("No silent recording")


class PitchMask:
    """Fold all live cues onto a single anonymous strip; never show the lane."""

    def __init__(self):
        self.title = font(26)
        self.detail = font(18)
        self.back = Image.new("RGB", (900, 638), "#1b102c")
        bg = ImageDraw.Draw(self.back)
        for y in range(638):
            bg.line((0, y, 900, y), fill=(23 + y // 39, 13, 43 + y // 28))
        for x in range(66, 900, 96):
            bg.line((x, 0, x, 637), fill="#382146")
        for y in range(28, 637, 80):
            bg.line((0, y, 900, y), fill="#382146")
        bg.rounded_rectangle(
            (394, 18, 506, 469), radius=26, fill="#140e25", outline="#59406b"
        )
        bg.line((44, 448, 856, 448), fill="#ffd57b", width=4)
        label(bg, "Visual input", 192, 206, self.title)
        label(bg, "Key positions hidden", 192, 242, self.detail, "#e4c4f8")
        label(bg, "Silent demo", 703, 206, self.title)
        label(bg, "Screen cues only", 703, 242, self.detail, "#e4c4f8")
        for x in range(27, 862, 85):
            bg.rounded_rectangle((x, 475, x + 80, 616), radius=6, fill="#eee9e7")
        for x in (88, 173, 343, 428, 513, 683, 768):
            bg.rounded_rectangle((x, 475, x + 47, 564), radius=6, fill="#241b31")
        self.pulse = -10

    def apply(self, frame, page, now):
        rgb = np.asarray(frame)
        area = rgb[150:585, 211:1068]
        lit = (area[:, :, 2] > 215) & (area[:, :, 1] > 95) & (area[:, :, 0] < 217)
        hot = np.flatnonzero(lit[410])
        if hot.size > 27 and now - self.pulse > 0.35:
            # An instantaneous pointer action. No key identities are retained.
            page.mouse.click(float(211 + np.median(hot)), 739)
            self.pulse = now
        # No unfiltered image leaves this function.
        frame.paste(self.back, (190, 143))
        draw = ImageDraw.Draw(frame)
        draw.rectangle((172, 98, 1107, 149), fill="#5a0b21")
        draw.line((172, 148, 1107, 148), fill="#e1a251", width=3)
        active = (lit.sum(axis=1) > 29).astype(np.int8)
        bands = np.flatnonzero(np.diff(np.pad(active, (1, 1)))).reshape(-1, 2)
        for a, b in bands:
            if b - a > 8:
                draw.rounded_rectangle(
                    (600, int(a) + 150, 680, int(b) + 149),
                    radius=10,
                    fill="#c78dff",
                    outline="#c0f2ff",
                    width=3,
                )
        if now - self.pulse < 0.20:
            draw.rounded_rectangle((216, 591, 1066, 609), radius=7, fill="#ffd469")
            draw.ellipse((616, 567, 664, 615), outline="white", width=4)


def run(page, base, game, out):
    page.add_init_script(MUTE)
    page.route(
        "**/*",
        lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort(),
    )
    page.goto(base + "/index.html?lang=en#" + game)
    for selector in (
        "#choose",
        "#role [data-value=agent]",
        "#mode [data-value=single]",
        "#level [data-value='1']",
        "#seedMode [data-value=official]",
        "#save",
    ):
        page.locator(selector).click()
    page.locator("#start").click()
    page.locator("#stage").wait_for()
    mask = PitchMask() if game == "duet" else None
    out.mkdir(exist_ok=True, parents=True)
    movie = SilentVideo(out / "raw.mp4")
    t0 = time.perf_counter()
    entered = was_on = False
    checks = 0
    pulse = -2.0
    result_at = None
    summary = None
    small = font(15)
    try:
        while True:
            t = time.perf_counter() - t0
            if t > 160:
                raise RuntimeError("No visible results in 160 seconds")
            if result_at is None and not page.locator("#stage").is_visible():
                text = page.locator("body").inner_text()
                if "/ 1000" in text or "/ 1,000" in text:
                    result_at = t
                    summary = visible_result(text)
            frame = Image.open(
                io.BytesIO(page.screenshot(type="jpeg", quality=94))
            ).convert("RGB")
            if result_at is None and mask:
                if not entered and t >= 1.4:
                    page.mouse.click(640, 400)
                    entered = True
                if entered:
                    mask.apply(frame, page, t)
            elif result_at is None:
                pixel = frame.getpixel((796, 415))
                if not isinstance(pixel, tuple) or len(pixel) != 3:
                    raise ValueError("Expected an RGB frame")
                r, g, b = pixel
                on = r > 221 and g > 190 and b < 187
                if on and not was_on and t > 3.2:
                    checks += 1
                    # Visual-only illustration; no inference about the unheard audio.
                    if checks % 2:
                        page.mouse.click(640, 682)
                        pulse = t
                was_on = on
                if t - pulse < 0.36:
                    radius = 11 + int(61 * (t - pulse))
                    ImageDraw.Draw(frame).ellipse(
                        (640 - radius, 682 - radius, 640 + radius, 682 + radius),
                        outline="#fff5dc",
                        width=4,
                    )
            draw = ImageDraw.Draw(frame)
            if result_at is not None:
                draw.rectangle((1057, 8, 1265, 54), fill="#101525")
            draw.rounded_rectangle((1108, 9, 1200, 52), radius=9, fill="#101525")
            label(draw, "SILENT", 1154, 30, small, "#ffd374")
            movie.put(frame, t)
            if result_at is not None and t - result_at >= 3.4:
                break
    finally:
        movie.close()
    meta = {
        "video": "raw.mp4",
        "start_s": 0,
        "result_s": round(result_at, 3),
        "end_s": round(movie.n / FPS - 0.05, 3),
        "round": summary,
        "source": f"Local Arena {game} L1, official single round, silent visual assistance, no model inference",
    }
    (out / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("Finished", game, meta, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("game", choices=["chorus", "duet"])
    game = parser.parse_args().game
    with serve_arena() as base, sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True,
            executable_path=chromium_path(),
            args=["--mute-audio", "--disable-renderer-backgrounding"],
        )
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            run(page, base, game, OUT / game)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
