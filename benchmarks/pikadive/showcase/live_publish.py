"""Render an Arena-verified live model recording with clearly labelled narration.

The input is a recording directory. Only video from the isolated browser is
used; its audio is deliberately omitted. Narration is synthesized locally in
Chinese and English. Optional Arena voice cues are selected by their event ID.
No game audio stream or music is copied into the output.

An optional --script JSON uses raw.webm timestamps in seconds. For example
{"end_s": 20.0, "cues": [
  {"s": 3.0, "zh": "留意画面变化。", "en": "Watch the scene change."},
  {"event": "studio_s_night"}
]}
An event selects the matching Arena voice event and its bilingual clip.
Narration cues are synthesized. start_s and end_s, when supplied, are raw
video timestamps within the verified game interval.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from itertools import pairwise
from pathlib import Path

from dialogue_panel import composite, panel, text_track
from render_reel import (
    VOICE,
    arrange,
    exec_ff,
    read,
    show_header,
    stamp,
    subtitles,
    write,
)


def probe_duration(path: Path) -> float:
    return float(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "csv=p=0",
                str(path),
            ]
        )
    )


def cue(s: float, zh: str, en: str) -> dict:
    return {"s": round(s, 3), "zh": zh, "en": en}


# These describe the task rather than claiming a particular model action.
TASKS = {
    "A1": (
        "三仙归洞",
        "Where’s the Ball?",
        "观察杯子的换位，找出藏球的杯子。",
        "Watch the cups and find the hidden ball.",
    ),
    "A2": (
        "画路救企鹅",
        "Draw a Way Home",
        "画出通路，帮助企鹅安全回家。",
        "Draw paths to guide the penguin home.",
    ),
    "B1": (
        "就这张！",
        "That One!",
        "听取指令，从照片中选出对应的一张。",
        "Listen to the cue and select the matching photo.",
    ),
    "B2": (
        "旋律烟花",
        "Catch the Chorus",
        "根据现场提示完成节奏任务。",
        "Follow the live cues in the rhythm task.",
    ),
    "B3": (
        "无声片拟音师",
        "Foley Studio",
        "观察画面，为动作配上合适的音效。",
        "Watch the scene and match its sound effects.",
    ),
    "C1": (
        "我没叫你停！",
        "Not You!",
        "留意语音指令的变化，及时调整操作。",
        "Listen for changes and adjust the action.",
    ),
    "C2": (
        "一起做海报",
        "Poster Partners",
        "和搭档一起完成海报，跟进最新要求。",
        "Build the poster while following new requests.",
    ),
    "D1": (
        "失忆快递员",
        "Memory Express",
        "记住任务线索，按要求完成递送。",
        "Remember the clues and complete the deliveries.",
    ),
    "D2": (
        "音乐节总导演",
        "Festival Manager",
        "根据现场要求协调音乐节任务。",
        "Coordinate festival tasks as requests arrive.",
    ),
    "E1": (
        "乐队搭档",
        "Play a Duet",
        "观察并跟进搭档的实时提示。",
        "Follow the partner’s live cues.",
    ),
    "E2": (
        "会前改周报",
        "Deadline Desk",
        "根据最新要求修改文档内容。",
        "Update the document as requests arrive.",
    ),
    "E3": (
        "直播隐私保护",
        "Live Privacy Guard",
        "观察直播画面，按要求保护隐私。",
        "Watch the live view and protect private details.",
    ),
    "E4": (
        "机械臂流水线分拣",
        "Conveyor Robot",
        "跟进流水线上的分拣指令。",
        "Follow the sorting instructions on the conveyor.",
    ),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "recording", type=Path, help="Directory containing raw.webm and Arena evidence"
    )
    parser.add_argument(
        "output", type=Path, help="Output directory for MP4 and evidence"
    )
    parser.add_argument("--script", type=Path, help="Optional scene narration JSON")
    args = parser.parse_args()
    publish(args.recording.resolve(), args.output.resolve(), args.script)


def scripted_lines(
    script: dict, report: dict, game_start: float, start: float, end: float
) -> list[dict]:
    """Resolve explicit narration and actual Arena voice events on the raw clock."""
    manifest = read(VOICE / "manifest.json")["clips"]
    events = [e for e in report.get("events", []) if e.get("type") == "voice"]
    lines = []
    for item in script["cues"]:
        if "event" in item:
            matches = [e for e in events if e["data"]["clip"] == item["event"]]
            occurrence = item.get("occurrence")
            if occurrence is None and len(matches) != 1:
                raise ValueError(
                    f"Expected exactly one voice event for {item['event']}"
                )
            if occurrence is not None and (
                type(occurrence) is not int or not 0 <= occurrence < len(matches)
            ):
                raise ValueError(f"Invalid voice occurrence for {item['event']}")
            event = matches[0 if occurrence is None else occurrence]
            key = item["event"]
            raw_time = game_start + event["ms"] / 1000
            line = {
                "s": round(raw_time - start, 3),
                "clip": key,
                "role": "request",
                "trim": event["data"].get("trimMs", 0),
                **{
                    lang: manifest[lang + "." + key]["text"].strip().replace(" ,", ",")
                    for lang in ("zh", "en")
                },
            }
        else:
            raw_time = float(item["s"])
            line = cue(raw_time - start, item["zh"], item["en"])
        if not start <= raw_time < end:
            raise ValueError(f"Cue outside source interval: {item}")
        lines.append(line)
    if not lines or any(b["s"] <= a["s"] for a, b in pairwise(lines)):
        raise ValueError("Script cues must be nonempty and strictly ordered")
    return lines


def label_sources(path: Path, lines: list[dict], duration: float) -> None:
    """Keep the source label visible for the full time its caption is shown."""
    text = path.read_text(encoding="utf-8-sig")
    text = (
        "\n".join(line for line in text.splitlines() if ",State,," not in line) + "\n"
    )

    def state(a: float, b: float, label: str) -> str:
        if b - a < 0.025:
            return ""
        return (
            f"Dialogue: 0,{stamp(a, True)},{stamp(b, True)},State,,0,0,0,,"
            + r"{\pos(335,895)\fad(35,40)}"
            + label
            + "\n"
        )

    previous = 0.0
    for i, line in enumerate(lines):
        begin = line["s"]
        until = lines[i + 1]["s"] if i + 1 < len(lines) else duration
        visible_end = min(until, max(line["end"], min(line["end"] + 1.75, begin + 4.9)))
        text += state(previous, begin, "同步解说   Narration")
        text += state(
            begin,
            visible_end,
            "场内语音   Arena cue" if "clip" in line else "同步解说   Narration",
        )
        previous = visible_end
    text += state(previous, duration, "同步解说   Narration")
    path.write_text(text, encoding="utf-8-sig")


def publish(recording: Path, output: Path, script_path: Path | None = None) -> None:
    meta = read(recording / "meta.json")
    report = read(recording / "arena.json")
    code = meta["code"]
    if code not in TASKS or meta.get("accepted") is not True:
        raise ValueError("Expected an accepted Arena recording")
    if meta.get("model") != "Qwen3.6-35B-A3B":
        raise ValueError("Expected the recorded 35B model")
    if code == "A1":
        if (
            report.get("mode") != "drill"
            or report.get("player", {}).get("type") != "agent"
        ):
            raise ValueError("Expected an agent Cups drill")
        round_report = report["rounds"][meta["round_index"]]
        if (
            round_report.get("correct") is not True
            or round_report.get("outcome") != "correct"
            or round_report.get("flags")
            or report.get("summary", {}).get("flags")
        ):
            raise ValueError("Cups round was not valid and correct")
        score = round_report["points"]
    else:
        if (
            report.get("mode") != "single"
            or report.get("role") != "agent"
            or report.get("id") != meta["game"]
            or report.get("pass") is not True
            or report.get("voided")
        ):
            raise ValueError("Expected a valid, passed single agent round")
        score = report["score"]
    if score != meta["score"]:
        raise ValueError("Score differs from the Arena export")
    game_start = float(meta["start_s"])
    end = float(meta["result_s"]) - 0.18
    script = read(script_path) if script_path else None
    start = float(script.get("start_s", game_start)) if script else game_start
    if script:
        requested_end = float(script.get("end_s", end))
        if start < game_start or requested_end > end:
            raise ValueError("Script trim must stay within the verified game interval")
        end = requested_end
    movie = recording / "raw.webm"
    if not movie.is_file() or not (0 <= start < end <= probe_duration(movie)):
        raise ValueError("Invalid source video interval")
    if code in ("B2", "E1") and not meta.get("visual_masked"):
        raise ValueError(
            "Music task video must have its score and keys masked before publishing"
        )
    trace = [
        json.loads(line)
        for line in (recording / "trace.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    actions = sorted(
        (
            a
            for a in trace
            if a.get("type") == "action"
            and a.get("ok") is True
            and start <= float(a["t"]) < end
        ),
        key=lambda a: float(a["t"]),
    )
    if not actions:
        raise ValueError("No accepted model actions in the video interval")
    duration = round(end - start, 3)
    if duration < 5:
        raise ValueError("Recording too short for narration")
    title, english, zh, en = TASKS[code]
    lines = [cue(0.15, zh, en)]
    descriptions = {
        "click": ("发出点击指令。", "A click command is sent."),
        "double_click": ("发出双击指令。", "A double click is sent."),
        "right_click": ("发出右键指令。", "A right click is sent."),
        "move": ("移动鼠标位置。", "The pointer is moved."),
        "drag": ("发出拖动指令。", "A drag command is sent."),
        "stroke": ("发出绘制轨迹。", "A drawing stroke is sent."),
        "press": ("发出按键指令。", "A key press is sent."),
        "type": ("发出文字输入。", "Text input is sent."),
        "say": ("发出语音回复指令。", "A spoken reply is requested."),
    }
    if script:
        lines = scripted_lines(
            script, round_report if code == "A1" else report, game_start, start, end
        )
    else:
        for action in actions:
            t = round(float(action["t"]) - start, 3)
            verb = str(action.get("line", "")).split(maxsplit=1)
            if (
                not verb
                or verb[0] not in descriptions
                or t < lines[-1]["s"] + 5.0
                or t > duration - 3.8
                or len(lines) >= 8
            ):
                continue
            lines.append(cue(t, *descriptions[verb[0]]))

    tag = f"{code}-{meta['game']}-L{meta['level']}"
    output.mkdir(parents=True, exist_ok=True)
    mp4 = output / (tag + ".mp4")
    if mp4.exists():
        raise FileExistsError(f"Output already exists: {mp4}")
    work = output / ".render" / tag
    work.mkdir(parents=True, exist_ok=True)
    spec = {
        "number": code,
        "title": title,
        "english": english,
        "code": code,
        "level": meta["level"],
        "replay": False,
        "live": True,
    }
    show_header(spec, work / "banner.png")
    arrange(work, spec, lines, duration)
    subtitles(lines, work, output / (tag + ".srt"))
    panel(work)
    text_track(work, lines, duration)
    label_sources(work / "captions.ass", lines, duration)
    write(work / "lines.json", lines)
    write(
        output / (tag + ".evidence.json"),
        {
            "metadata": meta,
            "arena": report,
            "recording": recording.name,
            "narration": "Narration is synthesized locally. Arena cues use the bilingual game voice assets.",
            "script": script,
            "accepted_actions": len(actions),
            "action_trace": actions,
        },
    )
    exec_ff(
        "-ss",
        str(start),
        "-t",
        str(duration),
        "-i",
        movie,
        "-i",
        "banner.png",
        "-i",
        "zh.wav",
        "-i",
        "en.wav",
        "-i",
        "panel.png",
        "-filter_complex_threads",
        "3",
        "-filter_complex",
        composite(duration),
        "-map",
        "[out]",
        "-map",
        "2:a",
        "-map",
        "3:a",
        "-t",
        str(duration),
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
        "handler_name=中文解说",
        "-metadata:s:a:1",
        "handler_name=English narration",
        "-disposition:a:0",
        "default",
        "-disposition:a:1",
        "0",
        "-movflags",
        "+faststart",
        "-metadata",
        f"title=Pikadive Arena {code} {title}",
        "-metadata",
        "comment=Live 35B model actions; post-produced narration",
        mp4,
        cwd=work,
    )
    print(
        f"Rendered {mp4} ({duration:.2f}s, {len(actions)} accepted commands)",
        flush=True,
    )


if __name__ == "__main__":
    main()
