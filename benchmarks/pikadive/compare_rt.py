"""Build the public score table from untouched Arena exports and redacted timings."""
from __future__ import annotations

import base64
import csv
import json
from pathlib import Path
import re
from statistics import median
from typing import Any

from arena_games import GAMES, SPEECH_GAMES, MUSIC_GAMES, validate_export
from skydive_agent.actions.parser import parse_action_line

HERE = Path(__file__).resolve().parent
OUT = HERE / "round2"
# Per-task scores from the authors' paper, table 9, not measurements on this machine.
REFERENCE = {
    "cups": (355,768), "penguin": (316,716), "that": (330,994), "chorus": (93,430),
    "foley": (52,938), "stop": (680,972), "studio": (889,938), "courier": (934,1000),
    "festival": (546,982), "duet": (37,754), "desk": (924,989), "mask": (277,799),
    "robot": (456,311),
}
TITLES = ["三仙归洞", "画路救企鹅", "就这张！", "旋律烟花", "无声片拟音师",
          "我没叫你停！", "一起做海报", "失忆快递员", "音乐节总导演",
          "乐队搭档", "会前改周报", "直播隐私保护", "机械臂流水线分拣"]


def read_jsonl(path):
    entries = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
    assert len(entries) == len({r["id"] for r in entries}) == 159
    return {r["id"]:r for r in entries}


def evaluate(row):
    lines = row.get("reply", "").strip().splitlines()
    cmd = parse_action_line(lines[0]) if lines and "error" not in row else None
    if cmd is None or cmd.verb != "click" or cmd.args.get("button", "left") != "left":
        return 0,0
    x,y,w,h = row["bbox"]
    px = cmd.args["x"]*row["size"][0]
    py = cmd.args["y"]*row["size"][1]
    return 1,int(x*1000 <= px <= (x+w)*1000 and y*1000 <= py <= (y+h)*1000)


def quality():
    old = read_jsonl(HERE/"results"/"agent-tp2.jsonl")
    new = read_jsonl(OUT/"verified.jsonl")
    assert set(old) == set(new)
    for idx, row in old.items():
        assert all(row[k] == new[idx][k] for k in ("payload_sha256","bbox","size","prompt"))
    return {
        "n":len(old), "same_reply":sum(old[k]["reply"] == new[k]["reply"] for k in old),
        "before":list(map(sum,zip(*map(evaluate,old.values())))),
        "after":list(map(sum,zip(*map(evaluate,new.values())))),
        "flips":sum(evaluate(old[k])[1] != evaluate(new[k])[1] for k in old),
    }


def timing(rows):
    fast = [r for r in rows if r["kind"] == "fast_action"]
    reflect = [r for r in rows if r["kind"] == "reflection"]
    delays = [b["t"]-a["t"] for a,b in zip(fast, fast[1:])]
    ttft = [r["ms"] for r in fast if r.get("ms") is not None]
    return {
        "decisions":len(fast),
        "median_gap_s":round(median(delays),3) if delays else None,
        "ttft_ms":round(median(ttft),1) if ttft else None,
        "reflection_s":round(sum(r["ms"] for r in reflect)/1000,3),
        "reflections":len(reflect),
    }

def score(mode, name, timings):
    original = mode == "before" and name in ("cups","penguin")
    directory = HERE/"results" if original else OUT/mode
    if mode == "before" and name == "stop":
        directory = directory/"incomplete"
    pattern = f"{name}-[0-9]*.json"
    files = list(directory.glob(pattern))
    if len(files) > 1:
        raise ValueError("Multiple exports in one scored run: " + name)
    if not files:
        return None
    report = json.loads(files[0].read_bytes())
    log_path = directory/((name+"-session.txt") if original else (name+".log"))
    log = log_path.read_text(encoding="utf8")
    try:
        row = validate_export(name, report)
    except ValueError as error:
        return {"invalid":str(error), "rounds":len(report.get("rounds",[])),
                "artifact":files[0].relative_to(HERE).as_posix()}
    # Cups has a separate schema with seedBase and no edition field.
    row.setdefault("edition", report.get("edition"))
    row.setdefault("seed", report.get("seed", report.get("seedBase")))
    if name in MUSIC_GAMES:
        raise ValueError("Music is outside this adapter's supported modalities")
    if name in SPEECH_GAMES:
        pcm = re.search(r"Audio: (\d+) samples, (\d+)/(\d+) nonzero", log)
        if not pcm or int(pcm[2]) == 0:
            return {"invalid":"No speech audio passed through"}
        row["audio_s"] = round(int(pcm[1])/24000,2)
        row["transcripts"] = log.count("voice final=True")
    frame = re.search(r"Frames: (\d+)\. Duration: ([\d.]+)s", log)
    if not frame:
        raise ValueError("Missing capture statistics: " + name)
    row.update(frames=int(frame[1]), duration_s=float(frame[2]),
               fps=round(int(frame[1])/float(frame[2]),2),
               artifact=files[0].relative_to(HERE).as_posix(),
               stopped=log.count("Task stopped at"))
    row["withheld"] = log.count("transition withheld")
    row["ocr_ready"] = "Transition guard ready: True" in log
    row["rejected"] = log.count("accepted=False")
    row["review"] = "Review policy acknowledged by server" in log
    actions = re.findall(r"^\+([\d.]+)s (.+?) accepted=True$",log,flags=re.M)
    real = [float(t) for t,line in actions if not re.match(r"(?:say|done|noop|wait)\b",line)]
    if name in SPEECH_GAMES:
        # A user utterance may call for waiting. Report both matched & unmatched
        # segments so the latency statistic cannot hide the latter.
        final = [float(v) for v in re.findall(r"^\+([\d.]+)s voice final=True",log,flags=re.M)]
        gaps = []
        for moment, end in zip(final,final[1:]+[row["duration_s"]]):
            next_action = next((at for at in real if moment <= at < end), None)
            if next_action is not None:
                gaps.append(next_action - moment)
        row["speech_to_action_pairs"] = len(gaps)
        row["speech_to_action_s"] = round(median(gaps),3) if gaps else None
    row["wire_actions"] = len(real)
    row["first_action_s"] = real[0] if real else None
    if name == "cups":
        answers = [r["rtMs"] for r in report["rounds"] if r["rtMs"] is not None]
        correct = [r["rtMs"] for r in report["rounds"] if r["correct"]]
        row["median_response_ms"] = median(answers) if answers else None
        row["answered"] = len(answers)
        row["official_hit_ms"] = report["summary"].get("medianRtMs")
        if correct and abs(row["official_hit_ms"]-median(correct)) > 1:
            raise ValueError("Unexpected Arena correct-only reaction time")
    if name == "that":
        choices = [ev["data"] for rnd in report["rounds"] for ev in rnd["events"]
                   if ev["type"] == "choice"]
        answered = [ev["ms"] for ev in choices if ev["photo"] is not None]
        row.update(choice_count=len(choices), answered=len(answered),
                   correct=sum(bool(ev["good"]) for ev in choices),
                   choice_ms=median(answered) if answered else None)
    if mode in ("release", "tracking", "rollback") and not row["ocr_ready"]:
        row["guard_warning"] = "Windows OCR was not active"
    if mode+"/"+name in timings:
        row.update(timing(timings[mode+"/"+name]))
    return row


def write_round_metrics(rows):
    """Keep native game metrics alongside each validated round, including zeros."""
    with (OUT/"rounds.csv").open("w", newline="", encoding="utf-8-sig") as out:
        table = csv.writer(out)
        table.writerow(["编号", "项目", "版本", "轮次", "本轮分数", "通过或命中", "官方分项", "来源"])
        for r in rows:
            for key, label in [("before","原策略"), ("initial","第一轮实时"), ("after","统一实时"), ("tracking","独立专项"), ("rollback","回退验证")]:
                scored = r.get(key)
                if not scored or "score" not in scored:
                    continue
                report = json.loads((HERE/scored["artifact"]).read_bytes())
                for i, (entry, points) in enumerate(zip(report["rounds"], scored["points"], strict=True), 1):
                    if r["id"] == "cups":
                        metrics = {k:entry.get(k) for k in ("outcome","rtMs","earlyClicks")}
                    else:
                        metrics = entry.get("metrics",{})
                    detail = "  |  ".join(f"{k} = {value}" for k,value in metrics.items())
                    if detail.lstrip().startswith(("=", "+", "-", "@")):
                        detail = "'" + detail
                    table.writerow([r["code"], r["title"], label, i, points,
                                    entry.get("correct", entry.get("pass")), detail, scored["artifact"]])


def check_comparable(rows):
    """Require matching official versions and seeds across valid runs of each game."""
    for row in rows:
        runs = {key: row[key] for key in ("before", "initial", "after", "tracking", "rollback")
                if row.get(key) and "score" in row[key]}
        if len(runs) < 2:
            continue
        for field in ("version", "edition", "seed"):
            values = {key: run.get(field) for key, run in runs.items()}
            if field != "edition" or row["id"] != "cups":
                if any(value is None or value == "" for value in values.values()):
                    raise ValueError(f"{row['code']}: missing {field} in valid exports {values}")
            if len(set(values.values())) != 1:
                raise ValueError(f"{row['code']}: inconsistent {field} in valid exports {values}")


def summarize_sets(rows):
    """Keep legacy mean keys and expose the exact task codes behind every mean."""
    check_comparable(rows)
    def valid(row, key):
        return bool(row[key] and "score" in row[key])

    before = [r for r in rows if valid(r, "before")]
    initial = [r for r in rows if valid(r, "initial")]
    final = [r for r in rows if valid(r, "after")]
    paired = [r for r in final if valid(r, "before")]
    triple = [r for r in paired if valid(r, "initial")]

    def means(subset, columns):
        if not subset:
            return {}
        return {k: round(sum(r[k]["score"] if k in ("before", "initial", "after") else r[k]
                             for r in subset) / len(subset), 2) for k in columns}

    def codes(subset):
        return [r["code"] for r in subset]

    return dict(
        valid=len(final), initial_valid=len(initial), before_valid=len(before), paired=len(paired),
        initial_means=means(initial, ["initial", "mini", "skydive"]),
        matched_means=means(paired, ["before", "after", "mini", "skydive"]),
        valid_means=means(final, ["after", "mini", "skydive"]),
        initial_tasks=codes(initial), before_tasks=codes(before), valid_tasks=codes(final),
        matched_tasks=codes(paired), triple_valid=len(triple), triple_tasks=codes(triple),
        triple_means=means(triple, ["before", "initial", "after", "mini", "skydive"]),
    )


def build():
    timings = json.loads((OUT/"timings.json").read_text(encoding="utf8"))
    rows: list[dict[str, Any]] = []
    for (name,game),title in zip(GAMES.items(),TITLES,strict=True):
        mini, sky = REFERENCE[name]
        rows.append(dict(id=name, code=game.code, title=title, mini=mini, skydive=sky,
                         before=score("before",name,timings), initial=score("after",name,timings),
                         after=score("release",name,timings),
                         tracking=score("tracking",name,timings) if name in ("cups", "studio", "that", "courier") else None,
                         rollback=score("rollback",name,timings) if name in ("cups", "studio") else None))
    output = dict(rows=rows, windows=quality(), **summarize_sets(rows))
    probe = OUT/"identity-validation.json"
    if probe.exists():
        summary = json.loads(probe.read_bytes())["summary"]
        output["probe"] = {key: sum(group[key] for group in summary)
                           for key in ("n","no_hint","nearest","tracker")}
    (OUT/"summary.json").write_text(json.dumps(output,indent=2,ensure_ascii=False)+"\n",encoding="utf8",newline="\n")
    with (OUT/"scores.csv").open("w",newline="",encoding="utf-8-sig") as out:
        table = csv.writer(out)
        table.writerow(["编号","项目","原策略","第一轮实时","统一实时","MiniSkydive（论文）","Skydive（论文）","独立专项（不计入均分）","回退验证（不计入均分）"])
        for r in rows:
            table.writerow([r["code"],r["title"],(r["before"] or {}).get("score"),
                            (r["initial"] or {}).get("score"),(r["after"] or {}).get("score"),
                            r["mini"],r["skydive"],(r["tracking"] or {}).get("score"),
                            (r["rollback"] or {}).get("score")])
    write_round_metrics(rows)
    template = (HERE / "realtime.template.html").read_text(encoding="utf8")
    logo = (HERE.parents[1] / "src/skydive_agent/api/volt.png").read_bytes()
    page = template.replace("__DATA__",json.dumps(output,ensure_ascii=False).replace("<",r"\u003c"))
    page = page.replace("__MASCOT__",base64.b64encode(logo).decode("ascii"))
    (OUT/"Pikadive-RT.html").write_text(page,encoding="utf8",newline="\n")
    return output


if __name__ == "__main__":
    result = build()
    print({k:v for k,v in result.items() if k != "rows"})
