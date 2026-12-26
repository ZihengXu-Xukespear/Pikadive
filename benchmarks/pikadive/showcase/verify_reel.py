"""Verify finished files and build the offline viewing page from the actual renders."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
from render_reel import exec_ff, read, write


def audit(dest, post, spec):
    tag = spec["tag"]
    mp4 = dest / spec["filename"]
    captions = read(post / "lines.json")
    srt = (dest / "subtitles" / f"{tag}.srt").read_text(encoding="utf-8-sig")
    report = read(dest / "reports" / f"{tag}.json")
    data = report.get("replay", report.get("practice"))
    passed = (
        data["correct"] if spec["code"] == "A1" else data["pass"] and not data["voided"]
    )
    assert bool(passed) == spec.get("passed", True)
    assert passed or spec.get("partial", False)
    assert spec["score"] == data.get("points", data["score"])
    assert len(captions) == srt.count("-->") == spec["captions"]
    assert all(c["zh"] in srt and c["en"] in srt for c in captions)
    assert all(0 <= c["s"] < c["end"] <= spec["duration"] for c in captions)
    assert all(
        captions[i - 1]["end"] <= captions[i]["s"] for i in range(1, len(captions))
    )
    probe = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(mp4),
            ]
        )
    )
    video, zh, en = probe["streams"]
    assert video["codec_name"] == "h264" and video["pix_fmt"] == "yuv420p"
    assert (video["width"], video["height"], video["avg_frame_rate"]) == (
        1280,
        1080 if spec.get("dialogue") else 960,
        "30/1",
    )
    assert int(video["nb_frames"]) >= 30 * (spec["duration"] - 0.07)
    assert (
        max(
            abs(float(track["duration"]) - spec["duration"])
            for track in (video, zh, en)
        )
        < 0.08
    )
    assert zh["disposition"]["default"] == 1 and en["disposition"]["default"] == 0
    assert [t["tags"]["language"] for t in (zh, en)] == ["zho", "eng"]
    assert zh["codec_name"] == en["codec_name"] == "aac"
    # Decode every frame and both AAC streams, not just the MP4 headers.
    exec_ff(
        "-xerror", "-threads", "3", "-i", mp4, "-map", "0:v", "-an", "-f", "null", "-"
    )
    signals = []
    for n in [0, 1]:
        raw = exec_ff(
            "-xerror",
            "-i",
            mp4,
            "-map",
            f"0:a:{n}",
            "-ac",
            1,
            "-ar",
            12000,
            "-f",
            "s16le",
            "pipe:1",
        )
        pcm = np.frombuffer(raw, dtype="<i2").astype(float)
        for c in captions:
            part = pcm[round(c["s"] * 12000) : round(c["end"] * 12000)]
            assert np.sqrt(np.mean(part * part)) > 100, (mp4.name, n, c)
        signals.append(hashlib.sha256(raw).hexdigest())
    assert signals[0] != signals[1]
    assert (dest / "posters" / f"{tag}.jpg").stat().st_size > 8000
    # A separate copy of the English AAC stream serves local browsers that expose only track 1.
    (dest / "audio").mkdir(exist_ok=True)
    exec_ff(
        "-i",
        mp4,
        "-map",
        "0:a:1",
        "-vn",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        dest / "audio" / f"{tag}.m4a",
    )
    spec["sha256"] = hashlib.sha256(mp4.read_bytes()).hexdigest()
    print("OK", tag, spec["score"], spec["duration"], len(captions), flush=True)
    return spec


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("plan", type=Path)
    args = parser.parse_args()
    specs = []
    for task in read(args.plan):
        prefix = task["number"] + "-" + task["slug"] + "-L*"
        matches = [
            f
            for f in (
                args.work / ("dialogue" if task.get("dialogue") else "post")
            ).glob(prefix)
            if (args.dest / (f.name + ".mp4")).is_file()
        ]
        assert len(matches) == 1, (prefix, matches)
        folder = matches[0]
        spec = read(folder / "info.json")
        assert spec["metadata"] == task["metadata"]
        specs.append(audit(args.dest, folder, spec))
    write(args.dest / "manifest.json", specs)
    template = (
        Path(__file__)
        .with_name(
            "dialogue.template.html"
            if specs[0].get("dialogue")
            else "gallery.template.html"
        )
        .read_text(encoding="utf8")
    )
    payload = json.dumps(specs, ensure_ascii=False).replace("<", r"\u003c")
    (args.dest / "index.html").write_text(
        template.replace("__ITEMS__", payload), encoding="utf8"
    )
    (args.dest / "SHA256SUMS.txt").write_text(
        "".join(s["sha256"] + "  " + s["filename"] + "\n" for s in specs),
        encoding="utf8",
        newline="\n",
    )
    print(
        "Verified",
        len(specs),
        "files",
        sum(s["captions"] for s in specs),
        "bilingual cues",
    )


if __name__ == "__main__":
    main()
