"""Compare fixed Arena strategies using validated exports. No game or model calls."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from arena_games import GAMES, MUSIC_GAMES, validate_export

HERE = Path(__file__).resolve().parent
STRATEGIES = ("before", "initial", "after", "tracking", "rollback", "supplement", "upstream9")
LABELS = {
    "before": "35B 原策略", "initial": "35B 第一轮实时", "after": "35B 统一实时",
    "tracking": "35B 独立追踪", "rollback": "35B 回退验证",
    "supplement": "35B 独立补测＋屏幕保护", "upstream9": "9B 原版＋远端适配",
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf8"))


def validated(game, path, root):
    """Retain invalid exports as evidence without assigning them a score."""
    source = path.relative_to(root).as_posix()
    try:
        report = read_json(path)
        result = validate_export(game, report)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        return {"status": "invalid", "source": source, "reason": str(exc)}
    return {"status": "valid", "source": source, **result,
            "edition": report.get("edition"), "seed": report.get("seed", report.get("seedBase"))}


def discover(game, directory, root):
    files = sorted(directory.glob(f"{game}-[0-9]*.json"))
    if len(files) > 1:
        raise ValueError(f"Multiple exports for {game} in {directory}")
    return validated(game, files[0], root) if files else {"status": "missing"}


def score(run):
    return run.get("score") if run and run.get("status") == "valid" else None


def build(root=HERE):
    root = Path(root)
    previous = read_json(root / "round2" / "summary.json")
    by_id = {r["id"]: r for r in previous["rows"]}
    if len(by_id) != len(previous["rows"]) or set(by_id) != set(GAMES):
        raise ValueError("Round 2 summary must contain each Arena game exactly once")
    rows: list[dict] = []
    for name, game in GAMES.items():
        prior = by_id[name]
        if prior["code"] != game.code:
            raise ValueError(f"Unexpected code for {name}")
        runs = {}
        for strategy in STRATEGIES[:5]:
            old = prior.get(strategy)
            if name in MUSIC_GAMES:
                runs[strategy] = {"status": "excluded"}
            elif old and old.get("artifact"):
                runs[strategy] = validated(name, root / old["artifact"], root)
                if score(runs[strategy]) is not None and runs[strategy]["score"] != old.get("score"):
                    raise ValueError(f"Summary score differs from export: {name}/{strategy}")
            else:
                runs[strategy] = {"status": "missing"}
        for strategy, directory in (("supplement", root / "round3" / "supplement"),
                                    ("upstream9", root / "round3" / "upstream9")):
            runs[strategy] = ({"status": "excluded"} if name in MUSIC_GAMES
                              else discover(name, directory, root))
        if name not in MUSIC_GAMES and score(runs["upstream9"]) is None:
            retry = discover(name, root / "round3" / "retry9", root)
            if retry["status"] != "missing":
                retry["prior_attempt"] = runs["upstream9"]
                runs["upstream9"] = retry
        rows.append({"id": name, "code": game.code, "title": prior["title"],
                     "mini": prior["mini"], "skydive": prior["skydive"],
                     "excluded": name in MUSIC_GAMES, "runs": runs})

    eligible = [r for r in rows if not r["excluded"]]
    # Report each strategy on its own coverage, and a fixed common comparison
    # for the two main strategies. Never select the highest score per game.
    coverage = {key: [r["code"] for r in eligible if score(r["runs"][key]) is not None]
                for key in STRATEGIES}

    def means(subset, keys):
        if not subset:
            return {}
        return {key: round(sum(r[key] if key in ("mini", "skydive") else score(r["runs"][key])
                               for r in subset) / len(subset), 2) for key in keys}

    main_keys = ("after", "upstream9")
    def comparable(row, keys):
        runs = [row["runs"][k] for k in keys]
        if any(score(run) is None for run in runs):
            return False
        fields = ("version", "seed") if row["id"] == "cups" else ("version", "edition", "seed")
        return all(all(run.get(field) not in (None, "") for run in runs)
                   and len({run[field] for run in runs}) == 1 for field in fields)

    common = [r for r in eligible if comparable(r, main_keys)]
    common_keys = (*main_keys, "mini", "skydive")
    guard_keys = ("supplement", "upstream9")
    guard_common = [r for r in eligible if comparable(r, guard_keys)]
    individual = {}
    for key in STRATEGIES:
        subset = [r for r in eligible if score(r["runs"][key]) is not None]
        individual[key] = means(subset, (key, "mini", "skydive"))
    return {"rows": rows, "coverage": coverage, "individual_means": individual,
            "common": {"strategies": list(main_keys), "tasks": [r["code"] for r in common],
                       "means": means(common, common_keys)},
            "guard_common": {"strategies": list(guard_keys), "tasks": [r["code"] for r in guard_common],
                             "means": means(guard_common, (*guard_keys, "mini", "skydive"))},
            "noncomparable": [r["code"] for r in eligible
                              if all(score(r["runs"][k]) is not None for k in main_keys)
                              and not comparable(r, main_keys)],
            "notes": ["B2 and E1 excluded from all means.",
                      "Paper references are published scores, not local reruns.",
                      "Supplement, tracking and rollback are independent runs; no per-task best selection.",
                      "9B uses the original agent with the independent screen guard enabled. "
                      "Supplement runs use the screen guard; 35B unified runs retain their recorded policy.",
                      "Main matched means require equal version, edition and seed (Cups has no edition).",
                      "Each strategy's coverage and matched reference means are listed separately."]}


def render(data):
    keys = STRATEGIES
    headers = ["编号", "项目", *(LABELS[k] for k in keys), "Mini 论文", "Skydive 论文"]
    table = []
    for r in data["rows"]:
        vals = [score(r["runs"][k]) for k in keys]
        table.append([r["code"], r["title"], *vals, r["mini"], r["skydive"]])

    def cell(v):
        return "—" if v is None else str(v)

    lines = ["# Arena 13 项对比", "",
             "B2、E1 为音乐项目，所有本地均分均排除。缺失或无效显示为 —，有效零分保留。",
             "各策略独立列出，补测、追踪和回退结果不替换统一实时成绩。论文数据来自原作者报告。",
             "9B 使用原版代理、归一化坐标、单次复核上限 256 token、远端浏览器适配和换关保护。35B 补测也启用换关保护。35B 统一实时沿用原有策略，主对比包含策略差异。只对缺失或校验不通过的任务补跑，保留首次有效成绩，包括零分。",
             "", "| " + " | ".join(headers) + " |",
             "| " + " | ".join(["---"] * len(headers)) + " |"]
    lines.extend("| " + " | ".join(map(cell, row)) + " |" for row in table)
    lines += ["", "## 同口径平均", "",
              "统一实时 35B 与原版 9B 的共同有效且版本、版本类型和种子一致的项目用于主对比。每列均值按项目等权计算。",
              "", "共同项目 " + (", ".join(data["common"]["tasks"]) or "暂无"), ""]
    if data["noncomparable"]:
        lines += ["版本、版本类型或种子不一致，已从主对比排除 " + ", ".join(data["noncomparable"]), ""]
    if data["common"]["means"]:
        lines += ["| 策略 | 均分 |", "| --- | --- |"]
        for k, v in data["common"]["means"].items():
            lines.append(f"| {LABELS.get(k, 'Mini 论文' if k == 'mini' else 'Skydive 论文')} | {v} |")
    lines += ["", "## 屏幕保护共同项目", "",
              "仅比较独立补测与 9B 均有效且版本、版本类型和种子一致的项目。", "",
              "共同项目 " + (", ".join(data["guard_common"]["tasks"]) or "暂无"), ""]
    if data["guard_common"]["means"]:
        lines += ["| 策略 | 均分 |", "| --- | --- |"]
        for k, v in data["guard_common"]["means"].items():
            lines.append(f"| {LABELS.get(k, 'Mini 论文' if k == 'mini' else 'Skydive 论文')} | {v} |")
    lines += ["", "## 各策略覆盖与同项目参考", "",
              "| 策略 | 项目 | 本地均分 | Mini 论文 | Skydive 论文 |",
              "| --- | --- | --- | --- | --- |"]
    for k in keys:
        m = data["individual_means"][k]
        lines.append("| " + " | ".join([LABELS[k], ", ".join(data["coverage"][k]) or "暂无",
                                         cell(m.get(k)), cell(m.get("mini")), cell(m.get("skydive"))]) + " |")
    lines += ["", "## 来源与校验", "",
              "分数来自通过官方导出结构校验的单次运行。缺失或无效原因保存在 JSON 中。", ""]
    for r in data["rows"]:
        for k in keys:
            run = r["runs"][k]
            if run["status"] == "invalid":
                lines.append(f"- {r['code']} {LABELS[k]}：无效，{run['source']}，{run['reason']}")
    return "\n".join(lines) + "\n", headers, table


def write(data, output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    markdown, headers, table = render(data)
    (output / "ARENA.zh-CN.md").write_text(markdown, encoding="utf8")
    (output / "ARENA.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    with (output / "ARENA.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerows(table)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=HERE)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = build(args.root)
    write(result, args.output or args.root / "round3")
    print("Common tasks:", ", ".join(result["common"]["tasks"]) or "none")
