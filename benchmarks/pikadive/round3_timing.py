"""Summarize de-identified event timings for fixed Arena runs, without joining private logs."""
from __future__ import annotations

import csv
import json
from pathlib import Path
import re
from statistics import median

from arena_games import GAMES, validate_export

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / "round3"


def summarize(events: list[dict]) -> dict:
    fast = [e for e in events if e["kind"] == "fast_action"]
    decision = [e["ms"] for e in fast if e.get("ms") is not None]
    review = [e["ms"] for e in events if e["kind"] == "reflection" and e.get("ms") is not None]
    return dict(
        steps=len(fast),
        noop_only=sum(e["verbs"] == ["noop"] for e in fast),
        first_token_ms=round(median(decision), 2) if decision else None,
        reflections=len(review),
        reflect_ms=round(median(review), 2) if review else None,
        reflect_total_s=round(sum(review) / 1000, 2),
    )


def tabulate():
    previous = json.loads((ROOT / "round2/timings.json").read_bytes())
    from compare_arena9 import build
    official = {row["id"]: row["runs"]["upstream9"] for row in build(ROOT)["rows"]}
    table = []
    for group in ["upstream9", "supplement", "release"]:
        if group == "release":
            records = {k.split("/")[1]: v for k, v in previous.items() if k.startswith("release/")}
            folder = ROOT / "round2/release"
        else:
            records = json.loads((RUNS / f"{group}-timings.json").read_bytes())
            folder = RUNS / group
        for game, desc in GAMES.items():
            if game not in records or desc.music:
                continue
            if group == "upstream9":
                if official[game]["status"] != "valid":
                    continue
                folder = (ROOT / official[game]["source"]).parent
            files = list(folder.glob(f"{game}-*.json"))
            if len(files) != 1:
                raise ValueError(f"Expected one validated {group}/{game} result")
            score = validate_export(game, json.loads(files[0].read_bytes()))["score"]
            text = (folder / f"{game}.log").read_text(encoding="utf8")
            timing = re.search(r"Frames: (\d+)\. Duration: ([\d.]+)s", text)
            accepted = re.findall(r"^\+[\d.]+s .* accepted=True$", text, flags=re.MULTILINE)
            table.append(dict(group=group, game=desc.code, score=score,
                              duration_s=float(timing[2]) if timing else None,
                              accepted=len(accepted), **summarize(records[game])))
    return table


def main():
    table = tabulate()
    with (RUNS / "timings.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(table[0]))
        writer.writeheader()
        writer.writerows(table)
    lines = ["# Arena 动作与复核耗时", "",
             "快速首字与单次复核列使用会话内中位数。复核累计是耗时相加，若有并行任务不能解释为独占时间。"
             "浏览器回执表示输入在隔离页面被接受，可能点空或点错。无操作步指该步只有 noop。"
             "时长从会话打开起算，包含模型观察与页面自动倒计时。横线表示没有对应计时。", ""]
    for group, title in [("upstream9", "9B 原版与远端配置"), ("release", "35B 上轮统一实时"),
                         ("supplement", "35B 普通模式补测")]:
        lines += ["## " + title, "",
                  "| 项目 | 得分 | 局长 s | 快速步数 | 仅无操作 | 浏览器接受 | 快速首字 ms | 复核次数 | 单次复核 ms | 复核累计 s |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for row in table:
            if row["group"] == group:
                vals = [row[k] for k in ("game", "score", "duration_s", "steps", "noop_only",
                                         "accepted", "first_token_ms", "reflections", "reflect_ms", "reflect_total_s")]
                lines.append("| " + " | ".join("—" if v is None else str(v) for v in vals) + " |")
        lines.append("")
    (RUNS / "TIMINGS.zh-CN.md").write_text("\n".join(lines) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
