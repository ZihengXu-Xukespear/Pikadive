"""Render a verified Arena replay or assisted practice as a bilingual MP4.

The input directory contains the unedited browser video and Arena's own exports.
Keep sources available. The outputs contain no desktop capture or music.
"""

from __future__ import annotations

import argparse
import base64
import json
import subprocess
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[3]
VOICE = ROOT / "skydive-arena" / "voice"
HZ = 24000
FONT = Path("C:/Windows/Fonts")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")


def exec_ff(*args, cwd=None, input_bytes=None):
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-y", *map(str, args)],
        check=True,
        cwd=cwd,
        input=input_bytes,
        stdout=subprocess.PIPE,
    ).stdout


def show_header(spec, path):
    canvas = Image.new("RGB", (1280, 56), "#101624")
    p = ImageDraw.Draw(canvas)

    def label(x, y, s, font, size, color, align="lm"):
        p.text(
            (x, y),
            s,
            font=ImageFont.truetype(str(FONT / font), size),
            fill=color,
            anchor=align,
        )

    yellow = "#ffdb59"
    p.rounded_rectangle((22, 11, 55, 44), 9, fill=yellow)
    p.polygon(
        [(41, 15), (29, 30), (37, 30), (34, 41), (48, 24), (40, 24)], fill="#171b27"
    )
    label(65, 26, "Pikadive", "segoeuib.ttf", 24, "#fcfbf6")
    label(178, 28, "ARENA  /  " + spec["number"], "segoeuib.ttf", 15, yellow)
    p.line((303, 17, 303, 39), fill="#3b4556", width=1)
    label(325, 27, spec["title"], "msyhbd.ttc", 21, "#f0f3fa")
    label(
        325 + len(spec["title"]) * 21 + 17,
        28,
        spec["english"],
        "segoeuisl.ttf",
        19,
        "#c8d2e2",
    )
    label(
        972,
        27,
        spec["code"] + "   ·   L" + str(spec["level"]),
        "segoeuib.ttf",
        17,
        "#e6e9f5",
        "rm",
    )
    p.rounded_rectangle(
        (993, 10, 1258, 46),
        radius=11,
        fill=("#293044" if spec["replay"] or spec.get("live") else "#23363c"),
    )
    label(
        1126,
        27,
        "35B 单局实录    /    LIVE"
        if spec.get("live")
        else "35B 操作回放    /    REPLAY"
        if spec["replay"]
        else "辅助练习    /    ASSISTED",
        "msyhbd.ttc",
        16,
        yellow if spec["replay"] or spec.get("live") else "#86efd9",
        "mm",
    )
    canvas.save(path)


def synthesize(out, captions):
    # System.Speech uses only the two local Windows desktop voices.
    entries = []
    for i, cue in enumerate(captions):
        if "clip" not in cue:
            for lang in ("zh", "en"):
                entries.append(
                    {
                        "lang": lang,
                        "text": cue[lang],
                        "request": cue.get("role") == "request",
                        "file": str(out / f"{i:02}-{lang}.wav"),
                    }
                )
    if not entries:
        return
    write(out / "say.json", entries)
    ps = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(
    24000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
    [System.Speech.AudioFormat.AudioChannel]::Mono)
$s = [System.Speech.Synthesis.SpeechSynthesizer]::new()
try {
    foreach ($item in (Get-Content -LiteralPath say.json -Raw -Encoding UTF8 | ConvertFrom-Json)) {
        if ($item.lang -eq 'zh') { $s.SelectVoice('Microsoft Huihui Desktop') }
        else { $s.SelectVoice('Microsoft Zira Desktop') }
        $s.Rate = if ($item.request) { 1 } else { 0 }
        $s.SetOutputToWaveFile($item.file,$format)
        $s.Speak($item.text)
        $s.SetOutputToNull()
    }
} finally { $s.Dispose() }
"""
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
        check=True,
        cwd=out,
    )


def source_lines(spec, report):
    manifest = read(VOICE / "manifest.json")["clips"]
    lines = list(spec.get("narration", []))
    for event in report.get("events", []):
        if event["type"] != "voice":
            continue
        key = event["data"]["clip"]
        cue = {
            "s": event["ms"] / 1000,
            "clip": key,
            "trim": event["data"].get("trimMs", 0),
        }
        for lang in ("zh", "en"):
            cue[lang] = manifest[lang + "." + key]["text"].strip().replace(" ,", ",")
        lines.append(cue)
    return sorted(lines, key=lambda k: k["s"])


def trim(pcm):
    idx = np.flatnonzero(np.abs(pcm.astype(float)) > 185)
    if len(idx) < 50:
        raise ValueError("Empty voice")
    return pcm[max(0, idx[0] - 300) : idx[-1] + 1350]


def arrange(out, spec, lines, duration):
    if not lines:
        raise ValueError("No dialogue or narration")
    synthesize(out, lines)
    for lang in ("zh", "en"):
        js = (VOICE / f"{lang}.js").read_text(encoding="utf8")
        library = json.loads(js.split(f"ArenaClips.{lang}=", 1)[1].rstrip(";\n\r "))
        mix = np.zeros(round(duration * HZ), dtype=float)
        for i, cue in enumerate(lines):
            start = cue["s"]
            limit = (
                (lines[i + 1]["s"] if i + 1 < len(lines) else duration) - start - 0.075
            )
            if limit < 0.35:
                raise ValueError(f"Overlapping captions: {i}, {limit:.2f}s")
            if "clip" in cue:
                buf = base64.b64decode(library[cue["clip"]])
                pcm = np.frombuffer(buf, dtype="<i2")
                if lang == "en":
                    pcm = pcm[round(cue["trim"] * HZ / 1000) :]
            else:
                with wave.open(str(out / f"{i:02}-{lang}.wav"), "rb") as w:
                    assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (
                        HZ,
                        1,
                        2,
                    )
                    pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
            pcm = trim(pcm)
            speed = max(1.0, len(pcm) / HZ / limit)
            if speed > 1.36:
                raise ValueError(f"Shorten {cue[lang]}: needs {speed:.2f}x")
            if speed > 1.001:
                cfg = ["-f", "s16le", "-ar", HZ, "-ac", 1]
                buf = exec_ff(
                    *cfg,
                    "-i",
                    "pipe:0",
                    "-af",
                    f"atempo={speed:.5f}",
                    *cfg,
                    "pipe:1",
                    input_bytes=pcm.tobytes(),
                )
                pcm = np.frombuffer(buf, dtype="<i2")[: int(HZ * limit)]
            wave_float = pcm.astype(float)
            # Balance dialogue loudness without clipping transients.
            gain = min(
                26500 / np.abs(wave_float).max(), 3480 / np.sqrt(np.mean(wave_float**2))
            )
            wave_float *= gain
            wave_float[:120] *= np.linspace(0, 1, 120)
            wave_float[-240:] *= np.linspace(1, 0, 240)
            t = round(start * HZ)
            mix[t : t + len(pcm)] += wave_float
            cue[lang + "_duration"] = round(len(pcm) / HZ, 3)
            cue["end"] = round(
                start
                + min(
                    limit,
                    max(1.95, cue.get("end", start) - start, len(pcm) / HZ + 0.24),
                ),
                3,
            )
        with wave.open(str(out / (lang + ".wav")), "wb") as w:
            w.setparams((1, 2, HZ, len(mix), "NONE", "not compressed"))
            w.writeframes(mix.clip(-32000, 32000).astype("<i2").tobytes())


def stamp(t, ass=False):
    ms = round(t * (100 if ass else 1000))
    seconds, rem = divmod(ms, 100 if ass else 1000)
    h, part = divmod(seconds, 3600)
    m, s = divmod(part, 60)
    if ass:
        return f"{h}:{m:02}:{s:02}.{rem:02}"
    return f"{h:02}:{m:02}:{s:02},{rem:03}"


def subtitles(lines, out, external):
    prefix = """[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 960
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: CN,Microsoft YaHei,33,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,5,10,10,0,1
Style: EN,Segoe UI,28,&H009ADFFF,&H009ADFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,10,10,0,1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    srt, ass = [], []
    for n, cue in enumerate(lines, 1):
        t, u = cue["s"], cue["end"]
        srt.append(f"{n}\n{stamp(t)} --> {stamp(u)}\n{cue['zh']}\n{cue['en']}\n\n")
        for lang, style, y in (("zh", "CN", 887), ("en", "EN", 926)):
            ass.append(
                f"Dialogue: 0,{stamp(t, True)},{stamp(u, True)},{style},,0,0,0,,"
                + rf"{{\pos(640,{y})\fad(55,75)}}"
                + cue[lang]
                + "\n"
            )
    (out / "captions.ass").write_text(prefix + "".join(ass), encoding="utf-8-sig")
    external.write_text("".join(srt), encoding="utf-8-sig")


def render(work, dest, item):
    spec = dict(item)
    file = work / spec["metadata"]
    meta = read(file)
    folder = file.parent
    if spec["code"] == "A1":
        clip = next(c for c in meta["clips"] if c["round"] == spec["round"])
        report = read(folder / meta["replay_export"])["rounds"][spec["round"] - 1]
        assert (
            clip["correct"]
            and report["correct"]
            and clip["scriptHash"] == report["scriptHash"]
        )
        start, end, movie = (
            clip["start"] + spec.get("cut", 0),
            clip["end"],
            folder / clip["movie"],
        )
        spec.update(
            score=report["points"],
            level=report["level"],
            metrics={
                "Swaps": report["params"]["swaps"],
                "Cups": report["params"]["cups"],
                "Choice": report["picks"][0]["slot"] + 1,
                "Correct": True,
            },
        )
        spec["result"] = "选对目标杯 · " + str(report["points"]) + " 分"
        spec["source"] = clip["source"]
        evidence = {"source": clip["source"], "replay": report}
    else:
        report = (
            read(folder / meta["evidence"]) if spec["code"] == "A2" else meta["round"]
        )
        if (not report["pass"] or report["voided"]) and not spec.get("partial"):
            raise ValueError(f"Unverified take: {file}")
        start, end, movie = meta["start_s"], meta["end_s"], folder / meta["video"]
        spec.update(
            score=report["score"], level=report["level"], metrics=report["metrics"]
        )
        spec["source"] = str(meta.get("source", "Official practice"))
        spec["result"] = str(report["score"]) + " / 1000"
        if spec["replay"]:
            assert meta["source_pass"]
        if spec.get("live"):
            assert meta["method"] == "model" and report["mode"] == "single"
        evidence = {
            "source": spec["source"],
            "replay" if spec["replay"] else "practice": report,
            **(
                {"additional_instruction": meta["instruction"]}
                if spec.get("live")
                else {}
            ),
        }
    if spec.get("dialogue"):
        if spec["code"] == "A1":
            end = min(
                end, clip["start"] + clip["timeline_ms"]["pickDone"] / 1000 + 0.54
            )
        else:
            end = min(
                end,
                (
                    meta["result_s"]
                    if "result_s" in meta
                    else start + report["ms"] / 1000
                )
                - 0.18,
            )
        if spec.get("action_end") is not None:
            end = min(end, start + spec["action_end"])
    length = round(end - start, 3)
    assert length > 5 and start >= 0 and movie.exists()
    tag = spec["number"] + "-" + spec["slug"] + "-L" + str(spec["level"])
    print(tag, "source", movie.name, "trim", round(start, 3), length, flush=True)
    out = work / ("dialogue" if spec.get("dialogue") else "post") / tag
    out.mkdir(exist_ok=True, parents=True)
    for sub in ["subtitles", "reports", "posters"]:
        (dest / sub).mkdir(exist_ok=True, parents=True)
    show_header(spec, out / "banner.png")
    dialog_report = {**report, "events": meta["voice"]} if "voice" in meta else report
    lines = source_lines(spec, dialog_report)
    if spec.get("dialogue"):
        lines = [q for q in lines if q["s"] < length - 0.45]
        spec["passed"] = bool(
            report.get("pass", report.get("correct", False))
            and not report.get("voided")
        )
    arrange(out, spec, lines, length)
    subtitles(lines, out, dest / "subtitles" / (tag + ".srt"))
    write(out / "lines.json", lines)
    write(dest / "reports" / (tag + ".json"), evidence)
    mp4 = dest / (tag + ".mp4")
    filters = (
        f"[0:v]trim=duration={length},setpts=PTS-STARTPTS,fps=30,"
        "scale=1280:800:flags=lanczos:out_range=tv,setparams=range=limited,setsar=1,pad=1280:960:0:56:color=0x101624[v];"
        "[v][1:v]overlay=0:0:eof_action=repeat,ass=captions.ass[subs];"
        f"color=c=0xFFDB59:s=1280x4:r=30:d={length}[line];"
        f"[subs][line]overlay=x='-1280+1280*t/{length}':y=956:shortest=1,format=yuv420p[out]"
    )
    if spec.get("dialogue"):
        from dialogue_panel import composite, panel, text_track

        panel(out)
        text_track(out, lines, length)
        filters = composite(length)
    exec_ff(
        "-ss",
        f"{start:.4f}",
        "-t",
        length,
        "-i",
        movie,
        "-i",
        "banner.png",
        "-i",
        "zh.wav",
        "-i",
        "en.wav",
        *(["-i", "panel.png"] if spec.get("dialogue") else []),
        "-filter_complex_threads",
        "3",
        "-filter_complex",
        filters,
        "-map",
        "[out]",
        "-map",
        "2:a",
        "-map",
        "3:a",
        "-t",
        length,
        "-c:v",
        "libx264",
        "-color_range",
        "tv",
        "-pix_fmt",
        "yuv420p",
        "-threads",
        "5",
        "-crf",
        "16",
        "-preset",
        "veryfast",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-ar",
        "48000",
        "-metadata:s:a:0",
        "language=zho",
        "-metadata:s:a:1",
        "language=eng",
        "-metadata:s:a:0",
        "handler_name=中文配音",
        "-metadata:s:a:1",
        "handler_name=English",
        "-disposition:a:0",
        "default",
        "-disposition:a:1",
        "0",
        "-movflags",
        "+faststart",
        "-metadata",
        "title=Pikadive Arena " + spec["number"] + " · " + spec["title"],
        "-metadata",
        "comment="
        + (
            "35B live practice"
            if spec.get("live")
            else "35B input replay"
            if spec["replay"]
            else "Assisted practice"
        ),
        mp4,
        cwd=out,
    )
    exec_ff(
        "-ss",
        spec.get("poster", min(length * 0.46, 10)),
        "-i",
        mp4,
        "-frames:v",
        "1",
        "-vf",
        "scale=768:648" if spec.get("dialogue") else "scale=768:576",
        "-q:v",
        "2",
        dest / "posters" / (tag + ".jpg"),
    )
    spec.update(tag=tag, filename=mp4.name, duration=length, captions=len(lines))
    write(out / "info.json", spec)
    print(tag, "OK,", len(lines), "captions", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("only", nargs="*")
    args = parser.parse_args()
    for item in read(args.plan):
        if not args.only or item["number"] in args.only:
            render(args.work.resolve(), args.dest.resolve(), item)


if __name__ == "__main__":
    main()
