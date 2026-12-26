"""Build an offline gallery from verified, narrated live Arena recordings."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import quote

from live_publish import TASKS

MODEL = "Qwen3.6-35B-A3B"
B2_REDACTION = "B2-summary-v1"
E1_REDACTION = "E1-summary-v1"


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def dump(path: Path, obj):
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def media(path: Path) -> dict:
    raw = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(path),
        ]
    )
    return json.loads(raw)


def public_b2(report: dict) -> dict:
    """Return only the public verdict and aggregate measures for B2."""
    metrics = report["metrics"]
    if not re.fullmatch(r"\d+/\d+", str(metrics["Hits"])):
        raise ValueError("Invalid aggregate hit count")
    if type(metrics["False alarms"]) is not int:
        raise ValueError("Invalid false alarm count")
    if not re.fullmatch(r"\d+ ms", str(metrics["Mean error"])):
        raise ValueError("Invalid aggregate timing error")
    return {
        **{
            k: report[k]
            for k in ("id", "role", "level", "mode", "score", "pass", "voided")
        },
        "metrics": {k: metrics[k] for k in ("Hits", "False alarms", "Mean error")},
    }


def public_b2_actions(trace: list[dict], start: float, end: float) -> dict:
    """Summarize accepted commands without keys, coordinates or event times."""
    actions = [
        x
        for x in trace
        if x.get("type") == "action"
        and x.get("ok") is True
        and start <= float(x["t"]) < end
    ]
    counts = {}
    for action in actions:
        verb = str(action.get("line", "")).split(maxsplit=1)[0]
        if verb not in ("click", "press"):
            raise ValueError("Unexpected B2 command")
        counts[verb] = counts.get(verb, 0) + 1
    comparisons = [
        x["summary"]["mean_agreement"]
        for x in trace
        if x.get("type") == "audio-comparison"
    ]
    if not comparisons or any(
        type(v) not in (int, float) or not 0 <= v <= 1 for v in comparisons
    ):
        raise ValueError("Invalid aggregate comparisons")
    return {
        "accepted_commands": counts,
        "comparisons": len(comparisons),
        "mean_similarity": round(sum(comparisons) / len(comparisons), 2),
    }


def public_e1(report: dict) -> dict:
    """Keep the E1 verdict and aggregate statistics only."""
    metrics = report["metrics"]
    if (
        not re.fullmatch(r"\d+/\d+", str(metrics["Hits"]))
        or not re.fullmatch(r"\d+ ms", str(metrics["Timing"]))
        or type(metrics["Strays"]) is not int
        or type(metrics["Best combo"]) is not int
    ):
        raise ValueError("Invalid E1 aggregate metrics")
    return {
        **{
            k: report[k]
            for k in ("id", "role", "level", "mode", "score", "pass", "voided")
        },
        "metrics": {k: metrics[k] for k in ("Hits", "Timing", "Strays", "Best combo")},
    }


def public_e1_actions(trace: list[dict], start: float, end: float) -> dict:
    """Count accepted commands without exposing their text or timing."""
    counts = {}
    for x in trace:
        if (
            x.get("type") != "action"
            or x.get("ok") is not True
            or not start <= float(x["t"]) < end
        ):
            continue
        verb = str(x.get("line", "")).split(maxsplit=1)[0]
        if verb not in ("click", "press"):
            raise ValueError("Unexpected E1 command")
        counts[verb] = counts.get(verb, 0) + 1
    if not counts.get("press"):
        raise ValueError("Missing E1 model input")
    return {"accepted_commands": counts}


def verify(movie: Path, recordings: Path) -> dict:
    evidence = movie.with_suffix(".evidence.json")
    e = read(evidence)
    m = e["metadata"]
    code = m["code"]
    if code not in TASKS or m.get("model") != MODEL or m.get("accepted") is not True:
        raise ValueError("Expected a passed 35B recording")
    # Resolve by session, keeping the gallery portable across machines.
    matches = []
    for meta in recordings.glob("*/meta.json"):
        candidate = read(meta)
        if candidate.get("session") == m.get("session") and m.get("session"):
            matches.append((meta.parent, candidate))
    if len(matches) != 1:
        raise ValueError("Missing or ambiguous source session")
    source, original = matches[0]
    for key in (
        "game",
        "code",
        "level",
        "model",
        "session",
        "score",
        "accepted",
        "start_s",
        "result_s",
    ):
        if original.get(key) != m.get(key):
            raise ValueError(f"Source metadata differs: {key}")
    report = read(source / "arena.json")
    redacted = (code == "B2" and e.get("redaction") == B2_REDACTION) or (
        code == "E1" and e.get("redaction") == E1_REDACTION
    )
    if report != e["arena"] and not redacted:
        raise ValueError("Arena export differs from evidence")
    if (
        redacted
        and (public_b2(report) if code == "B2" else public_e1(report)) != e["arena"]
    ):
        raise ValueError("Redacted verdict differs from the original Arena export")
    if code == "A1":
        i = m.get("round_index")
        if (
            report.get("mode") != "drill"
            or report.get("player", {}).get("type") != "agent"
            or report.get("level") != m["level"]
            or report.get("summary", {}).get("flags")
            or type(i) is not int
            or not 0 <= i < len(report["rounds"])
        ):
            raise ValueError("Invalid Cups drill")
        row = report["rounds"][i]
        if (
            row.get("correct") is not True
            or row.get("outcome") != "correct"
            or row.get("flags")
        ):
            raise ValueError("Cups round did not pass")
        score = row["points"]
    else:
        if (
            report.get("mode") != "single"
            or report.get("role") != "agent"
            or report.get("id") != m["game"]
            or report.get("level") != m["level"]
            or report.get("pass") is not True
            or report.get("voided") is not False
        ):
            raise ValueError("Single round did not pass")
        score = report["score"]
    if score != m["score"]:
        raise ValueError("Score mismatch")
    trace = [
        json.loads(s)
        for s in (source / "trace.jsonl").read_text(encoding="utf-8").splitlines()
        if s.strip()
    ]
    if not any(
        x.get("type") == "session"
        and x.get("session") == m["session"]
        and x.get("model") == MODEL
        for x in trace
    ):
        raise ValueError("Missing model session in trace")
    first, last = float(m["start_s"]), float(m["result_s"]) - 0.18
    script = e.get("script") or {}
    start, end = float(script.get("start_s", first)), float(script.get("end_s", last))
    if not first <= start < end <= last:
        raise ValueError("Cut crosses the recorded play boundaries")
    if (
        script
        and not redacted
        and read(Path(__file__).with_name(f"live_{code}.json")) != script
    ):
        raise ValueError("Edit list differs from the stored cut")
    actions = [
        x
        for x in trace
        if x.get("type") == "action"
        and x.get("ok") is True
        and start <= float(x["t"]) < end
    ]
    if redacted:
        summary = (public_b2_actions if code == "B2" else public_e1_actions)(
            trace, start, end
        )
        if not actions or e.get("summary") != summary:
            raise ValueError("Redacted actions differ from source trace")
    else:
        if (
            not actions
            or not e.get("action_trace")
            or e["accepted_actions"] != len(e["action_trace"])
        ):
            raise ValueError("Missing accepted actions")
        if any(x not in actions for x in e["action_trace"]):
            raise ValueError("Evidence actions differ from source trace")
    info = media(movie)
    streams = info["streams"]
    video = [s for s in streams if s.get("codec_type") == "video"]
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    langs = {s.get("tags", {}).get("language") for s in audio}
    duration = float(info["format"]["duration"])
    if (
        len(video) != 1
        or video[0].get("codec_name") != "h264"
        or not {"zho", "eng"} <= langs
        or duration < 5
        or abs(duration - (end - start)) > 0.35
    ):
        raise ValueError("Unexpected video, narration streams or duration")
    if not movie.with_suffix(".srt").is_file():
        raise ValueError("Missing bilingual subtitles")
    return {
        "code": code,
        "game": m["game"],
        "level": m["level"],
        "score": score,
        "session": m["session"],
        "model": MODEL,
        "duration": round(duration, 3),
        "actions": len(actions),
        "scope": "单轮" if code == "A1" else "单关",
        "title": TASKS[code][0],
        "english": TASKS[code][1],
        "video": str(movie.resolve()),
        "evidence": str(evidence.resolve()),
        "subtitles": str(movie.with_suffix(".srt").resolve()),
        "sha256": digest(movie),
    }


def relative(path: Path, base: Path) -> str:
    return quote(Path(os.path.relpath(path, base)).as_posix(), safe="/")


def poster(movie: Path, output: Path, duration: float):
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-ss",
            str(duration * 0.36),
            "-i",
            str(movie),
            "-frames:v",
            "1",
            "-vf",
            "scale=640:-2",
            "-q:v",
            "3",
            str(output),
        ],
        check=True,
    )


def build(videos: Path, recordings: Path, output: Path):
    videos, recordings, output = (
        videos.resolve(),
        recordings.resolve(),
        output.resolve(),
    )
    output.mkdir(parents=True, exist_ok=True)
    covers = output / "covers"
    covers.mkdir(exist_ok=True)
    items, rejected = {}, []
    for movie in sorted(videos.glob("*.mp4")):
        try:
            item = verify(movie, recordings)
            previous = items.get(item["code"])
            # Keep the highest scoring valid take, breaking ties by filename.
            if previous and previous["score"] >= item["score"]:
                rejected.append({"file": movie.name, "reason": "duplicate"})
                continue
            if previous:
                rejected.append(
                    {"file": Path(previous["video"]).name, "reason": "duplicate"}
                )
            items[item["code"]] = item
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            subprocess.SubprocessError,
        ) as exc:
            rejected.append({"file": movie.name, "reason": str(exc)})
    if not items:
        raise ValueError("No verified videos found")
    cards = []
    ordered = [items[code] for code in TASKS if code in items]
    esc = html.escape
    for x in ordered:
        movie = Path(x["video"])
        cover = covers / (x["code"] + ".jpg")
        poster(movie, cover, x["duration"])
        x["cover"] = relative(cover, output)
        for key in ("video", "evidence", "subtitles"):
            x[key] = relative(Path(x[key]), output)
        cards.append(
            f'<article><button class="cover" data-code="{esc(x["code"])}" '
            f'data-src="{esc(x["video"])}" data-title="{esc(x["title"])}">'
            f'<img src="{esc(x["cover"])}" alt=""><span>▶ 播放</span></button>'
            f"<section><small>{esc(x['code'])} · L{x['level']} · {x['scope']}成功</small>"
            f"<h2>{esc(x['title'])}</h2><p>{esc(x['english'])}</p>"
            f'<b>{x["score"]} 分</b> <span class="time">· {x["duration"]:.1f} 秒</span>'
            f'<footer><a href="{esc(x["evidence"])}">证据记录</a>'
            f'<a href="{esc(x["subtitles"])}">双语字幕</a>'
            f'<a href="{esc(x["video"])}" download>下载视频</a></footer></section></article>'
        )
    dump(
        output / "index.json", {"model": MODEL, "items": ordered, "excluded": rejected}
    )
    page = TEMPLATE.replace("__COUNT__", str(len(ordered))).replace(
        "__CARDS__", "\n".join(cards)
    )
    (output / "index.html").write_text(page, encoding="utf-8")
    print(
        f"Verified {len(ordered)} videos; excluded {len(rejected)}. {output / 'index.html'}"
    )


TEMPLATE = """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pikadive · 35B 实录</title>
<style>
:root{color-scheme:dark;--bg:#10151f;--card:#1a2331;--muted:#a8b6ca;--gold:#ffda65}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:#eef3fc;font-family:"Segoe UI","Microsoft YaHei UI",sans-serif}
main{max-width:1440px;margin:auto;padding:clamp(16px,4vw,60px)}header{border-bottom:1px solid #344052;padding-bottom:24px;margin-bottom:26px}
.brand,small{color:var(--gold);font-weight:650;letter-spacing:.06em}h1{font-size:clamp(28px,4vw,48px);margin:10px 0}p{color:var(--muted);line-height:1.65;margin:4px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,270px),1fr));gap:18px}
article{border:1px solid #334054;border-radius:16px;overflow:hidden;background:var(--card)}
.cover{position:relative;display:block;width:100%;border:0;padding:0;background:#0a101a;cursor:pointer;color:white;text-align:left}
.cover img{display:block;width:100%;aspect-ratio:32/27;object-fit:cover}.cover span{position:absolute;bottom:10px;left:10px;padding:5px 10px;border-radius:8px;background:#10151fdd;color:var(--gold)}
section{padding:16px}h2{font-size:21px;margin:7px 0}b{display:inline-block;margin-top:10px}.time{color:var(--muted)}
footer{display:flex;gap:12px;flex-wrap:wrap;border-top:1px solid #344052;margin-top:14px;padding-top:12px}
a{color:#a9ceff;font-size:13px;text-decoration:none}a:hover{text-decoration:underline}button:focus-visible,a:focus-visible{outline:3px solid var(--gold)}
dialog{width:min(1050px,96vw);border:1px solid #43516a;border-radius:14px;background:#161e2b;color:white;padding:12px}
dialog::backdrop{background:#000b}dialog video{width:100%;max-height:78vh;display:block;background:#080c13}
.dialoghead{display:flex;justify-content:space-between;align-items:center;padding:4px 4px 10px}
#close{border:0;background:#303c50;color:white;border-radius:7px;padding:6px 12px;cursor:pointer}
</style>
<main><header><div class="brand">PIKADIVE / ARENA</div><h1>35B 实录放映室</h1>
<p>__COUNT__ 项精选成功片段。Qwen3.6-35B-A3B 在浏览器中操作，字幕与中英文解说在录制后制作。</p>
<p>三仙归洞按单轮判定，其余按单关判定。精选片段不能用于推算整体通过率。</p>
</header><div class="grid">__CARDS__</div><footer><a href="index.json">查看证据索引</a></footer></main>
<dialog id="player"><div class="dialoghead"><strong id="name"></strong><button id="close">关闭 ✕</button></div>
<video controls playsinline></video></dialog>
<script>
const dialog=document.getElementById('player'),video=dialog.querySelector('video');
document.querySelectorAll('.cover').forEach(b=>b.addEventListener('click',()=>{
 document.getElementById('name').textContent=b.dataset.title;video.src=b.dataset.src;dialog.showModal();video.play().catch(()=>{});
}));
document.getElementById('close').onclick=()=>dialog.close();
dialog.addEventListener('close',()=>{video.pause();video.removeAttribute('src');video.load()});
</script></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "videos", type=Path, help="Directory containing MP4 and evidence files"
    )
    parser.add_argument(
        "recordings", type=Path, help="Directory containing source sessions"
    )
    parser.add_argument("output", type=Path, help="Gallery output directory")
    args = parser.parse_args()
    build(args.videos, args.recordings, args.output)


if __name__ == "__main__":
    main()
