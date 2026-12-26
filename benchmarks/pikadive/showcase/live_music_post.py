"""Prepare silent, masked B2 and E1 visuals with bilingual narration.

Run from the workspace with
  python live_music_post.py E1 RECORDING WORK OUTPUT
Pass --replace to replace an existing generated take. The original recording
and its Arena export remain untouched. Public evidence is checked against them.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from live_review import (
    B2_REDACTION,
    E1_REDACTION,
    MODEL,
    public_b2,
    public_b2_actions,
    public_e1,
    public_e1_actions,
    verify,
)
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
SIZE = (1280, 800)


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path: Path, obj):
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def font(size: int, chinese: bool = False):
    fonts = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Fonts"
    name = "msyh.ttc" if chinese else "segoeui.ttf"
    return ImageFont.truetype(str(fonts / name), size)


def gradient(size: tuple[int, int], top, bottom) -> Image.Image:
    image = Image.new("RGBA", size)
    draw = ImageDraw.Draw(image)
    for y in range(size[1]):
        t = y / max(1, size[1] - 1)
        color = tuple(
            round(a * (1 - t) + b * t) for a, b in zip(top, bottom, strict=True)
        )
        draw.line((0, y, size[0], y), fill=(*color, 255))
    return image


def centered(draw, x, y, zh, en, big=25, small=17):
    draw.text((x, y), zh, font=font(big, True), fill="#fff2c9", anchor="mm")
    draw.text((x, y + big + 4), en, font=font(small), fill="#b4c8df", anchor="mm")


def panel_overlay(code: str, output: Path, report: dict):
    """Cover all score and keyboard regions with opaque designed panels."""
    overlay = Image.new("RGBA", SIZE)
    if code == "E1":
        # The lower band spans the entire keyboard. The upper panel leaves
        # the stage curtains visible along both sides.
        overlay.paste(gradient((1224, 263), (29, 35, 59), (17, 22, 41)), (28, 520))
        d = ImageDraw.Draw(overlay)
        d.rectangle((100, 148, 1180, 168), fill="#1f2844")
        panel = gradient((1080, 572), (31, 40, 68), (19, 26, 47))
        overlay.paste(panel, (100, 168))
        d = ImageDraw.Draw(overlay)
        d.rounded_rectangle(
            (115, 182, 1165, 725), radius=23, outline="#536583", width=2
        )
        d.line((158, 300, 1122, 300), fill="#536583", width=2)
        d.text((155, 211), "PIKADIVE  /  ARENA", font=font(17), fill="#f7d36e")
        d.text((155, 243), "视觉反应", font=font(34, True), fill="#fff1c2")
        d.text((337, 252), "Visual response", font=font(21), fill="#b8cce5")
        d.text(
            (1120, 242),
            "现场画面  /  Live view",
            font=font(18, True),
            fill="#9ce2d2",
            anchor="rm",
        )
        steps = [
            ("画面感知", "Locate active column"),
            ("35B 读取标记", "Read cropped label"),
            ("执行输入", "Send model input"),
        ]
        for i, (zh, en) in enumerate(steps):
            left = 158 + i * 326
            d.rounded_rectangle(
                (left, 344, left + 300, 508),
                radius=17,
                fill="#273653",
                outline="#59708d",
                width=2,
            )
            d.text((left + 20, 361), f"0{i + 1}", font=font(19), fill="#ffda70")
            centered(d, left + 150, 421, zh, en, 23, 16)
            if i < 2:
                d.text(
                    (left + 313, 425), "›", font=font(30), fill="#ffda70", anchor="mm"
                )
        d.line((158, 555, 1122, 555), fill="#536583", width=2)
        d.text(
            (160, 588),
            "赛后核验  /  Verified after run",
            font=font(19, True),
            fill="#a8e5d4",
        )
        metrics = public_e1(report)["metrics"]
        stats = f"Arena   {metrics['Hits']}   ·   {metrics['Strays']} extras   ·   {report['score']}"
        d.text((160, 628), stats, font=font(25), fill="#fff1c2")
        d.text(
            (1120, 683),
            "统计来自 Arena 导出",
            font=font(15, True),
            fill="#9eb1ca",
            anchor="rm",
        )
    else:
        # Feather the outside of the covered regions, keeping their cores opaque.
        for box, zh, en in (
            ((440, 378, 840, 455), "实时声音比较", "Live sound comparison"),
            ((458, 630, 822, 750), "35B · 发射判断", "Launch decision"),
        ):
            x0, y0, x1, y1 = box
            shape = Image.new("L", SIZE)
            sd = ImageDraw.Draw(shape)
            sd.rectangle((x0 - 10, y0 - 10, x1 + 10, y1 + 10), fill=255)
            shape = shape.filter(ImageFilter.GaussianBlur(7))
            plate = gradient(SIZE, (33, 39, 69), (28, 29, 56))
            overlay.paste(plate, (0, 0), shape)
            d = ImageDraw.Draw(overlay)
            d.rounded_rectangle(
                box, radius=16, fill="#242b4b", outline="#6b7590", width=2
            )
            centered(d, (x0 + x1) // 2, (y0 + y1) // 2 - 12, zh, en, 21, 15)
    overlay.save(output)


def run(code: str, recording: Path, work: Path, output: Path, replace: bool):
    recording, work, output = recording.resolve(), work.resolve(), output.resolve()
    meta = read(recording / "meta.json")
    report = read(recording / "arena.json")
    trace = [
        json.loads(s)
        for s in (recording / "trace.jsonl").read_text(encoding="utf-8").splitlines()
        if s.strip()
    ]
    if (
        meta.get("code") != code
        or meta.get("model") != MODEL
        or meta.get("accepted") is not True
        or report.get("pass") is not True
        or report.get("voided") is not False
        or report.get("role") != "agent"
        or report.get("id") != meta.get("game")
        or report.get("score") != meta.get("score")
        or not any(
            x.get("type") == "session"
            and x.get("session") == meta["session"]
            and x.get("model") == MODEL
            for x in trace
        )
    ):
        raise ValueError("Expected a verified, passed 35B recording")
    redactor = public_b2 if code == "B2" else public_e1
    summarizer = public_b2_actions if code == "B2" else public_e1_actions
    redaction = B2_REDACTION if code == "B2" else E1_REDACTION
    start, end = float(meta["start_s"]), float(meta["result_s"]) - 0.18
    summary = summarizer(trace, start, end)
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        tmp = Path(tmp)
        stage, rendered = tmp / "stage", tmp / "rendered"
        stage.mkdir()
        panel_overlay(code, tmp / "overlay.png", report)
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(recording / "raw.webm"),
                "-i",
                str(tmp / "overlay.png"),
                "-filter_complex_threads",
                "3",
                "-filter_complex",
                "[0:v][1:v]overlay=0:0",
                "-an",
                "-fps_mode",
                "passthrough",
                "-c:v",
                "libvpx-vp9",
                "-deadline",
                "realtime",
                "-cpu-used",
                "8",
                "-threads",
                "6",
                "-crf",
                "26",
                "-b:v",
                "0",
                str(stage / "raw.webm"),
            ],
            check=True,
        )
        write(stage / "meta.json", {**meta, "visual_masked": True})
        write(stage / "arena.json", redactor(report))
        (stage / "trace.jsonl").write_text(
            "\n".join(json.dumps(x) for x in trace if x.get("type") == "action") + "\n",
            encoding="utf-8",
        )
        subprocess.run(
            [
                sys.executable,
                str(HERE / "live_publish.py"),
                str(stage),
                str(rendered),
                "--script",
                str(HERE / f"live_{code}.json"),
            ],
            check=True,
        )
        tag = f"{code}-{meta['game']}-L{meta['level']}"
        evidence = rendered / (tag + ".evidence.json")
        write(
            evidence,
            {
                "redaction": redaction,
                "metadata": {
                    k: meta[k]
                    for k in (
                        "game",
                        "code",
                        "level",
                        "start_s",
                        "result_s",
                        "accepted",
                        "model",
                        "score",
                        "session",
                    )
                },
                "arena": redactor(report),
                "summary": summary,
                "narration": "Locally synthesized Chinese and English narration. Game audio omitted.",
            },
        )
        verify(rendered / (tag + ".mp4"), recording.parent)
        names = [tag + ext for ext in (".mp4", ".srt", ".evidence.json")]
        if not replace and any((output / n).exists() for n in names):
            raise FileExistsError("Output exists. Use --replace to replace this take.")
        for name in names:
            shutil.copy2(rendered / name, output / name)
    print(f"Verified {code} output in {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("code", choices=("B2", "E1"))
    parser.add_argument("recording", type=Path)
    parser.add_argument("work", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args()
    run(args.code, args.recording, args.work, args.output, args.replace)


if __name__ == "__main__":
    main()
