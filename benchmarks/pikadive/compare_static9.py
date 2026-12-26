"""Compare frozen ScreenSpot-v2 and vLLM records without running inference.

Run in the Pikadive environment. The upstream parser is imported in a separate
interpreter so that the two skydive_agent packages cannot share module state.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

from summarize import normalize_reply

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
DEFAULT_UPSTREAM = PROJECT.parent / "MiniSkydive-Qwen35-9B"
FILES = ("ground-tp2", "detail-tp2", "agent-tp2", "agent-matched-tp2", "speed-tp1", "speed-tp2")
METADATA = ("test", "id", "split", "source", "category", "size", "sent", "jpeg")
PARSER_WORKER = """
import json, math, pathlib, sys
root = pathlib.Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
import skydive_agent.actions.parser as parser
if not pathlib.Path(parser.__file__).resolve().is_relative_to(root):
    raise RuntimeError("Parser loaded outside requested source tree")
out = []
for text in json.load(sys.stdin):
    line = text.strip().splitlines()[0] if text.strip() else ""
    cmd = parser.parse_action_line(line) if line else None
    if cmd and cmd.verb == "click" and cmd.args.get("button", "left") == "left":
        x, y = cmd.args.get("x"), cmd.args.get("y")
        out.append([x, y] if type(x) in (int, float) and type(y) in (int, float)
                   and math.isfinite(x) and math.isfinite(y) and x >= 0 and y >= 0 else None)
    else:
        out.append(None)
json.dump(out, sys.stdout, allow_nan=False)
"""


def read(path: Path) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()
            if line.strip()]
    ids = [row["id"] for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError(f"Duplicate IDs in {path.name}")
    return rows


def indexed(rows: list[dict]) -> dict:
    return {row["id"]: row for row in rows}


def align(left: list[dict], right: list[dict], fields: tuple[str, ...]) -> list[tuple[dict, dict]]:
    a, b = indexed(left), indexed(right)
    if len(a) != len(left) or len(b) != len(right) or a.keys() != b.keys():
        raise ValueError("Sample IDs differ or are duplicated")
    pairs = [(a[key], b[key]) for key in sorted(a)]
    for x, y in pairs:
        for field in fields:
            if field not in x or field not in y or x[field] != y[field]:
                raise ValueError(f"{x['id']}: different or missing {field}")
    return pairs


def hit(box: list, point: list | None, size: list) -> bool:
    if point is None:
        return False
    x, y, w, h = box
    px, py = point
    width, height = size
    return x * 1000 <= px * width <= (x+w) * 1000 and y * 1000 <= py * height <= (y+h) * 1000


def parser_points(rows: list[dict], source: Path) -> list:
    if not (source / "skydive_agent/actions/parser.py").is_file():
        raise FileNotFoundError(f"Missing parser under {source}")
    replies = [r.get("reply", "") if "error" not in r else "" for r in rows]
    process = subprocess.run(
        [sys.executable, "-I", "-c", PARSER_WORKER, str(source.resolve())],
        input=json.dumps(replies), capture_output=True,
        text=True, encoding="utf8", check=False,
    )
    if process.returncode:
        raise RuntimeError(f"Parser failed under {source}: {process.stderr.strip()}")
    points = json.loads(process.stdout)
    if len(points) != len(rows):
        raise RuntimeError("Parser returned an unexpected number of points")
    return points


def wilson(hits: int, n: int) -> list[float]:
    if not n:
        raise ValueError("Empty denominator")
    z = 1.9599639845
    p = hits / n
    center = p + z*z/(2*n)
    delta = z*math.sqrt((p*(1-p) + z*z/(4*n))/n)
    return [round(100*(center+s*delta)/(1+z*z/n), 2) for s in (-1, 1)]


def rates(points: list, rows: list[dict]) -> dict:
    if not rows or len(points) != len(rows):
        raise ValueError("Invalid point count")
    hits = sum(hit(r["bbox"], p, r["size"]) for p, r in zip(points, rows, strict=True))
    return dict(n=len(rows), parsed=sum(p is not None for p in points), hits=hits,
                pct=round(100*hits/len(rows), 2), wilson95=wilson(hits, len(rows)),
                errors=sum("error" in r for r in rows))


def ground_scores(rows: list[dict]) -> dict:
    """Keep the recorded strict score and reproduce the separate post-hoc rules."""
    strict, post, closed = [], [], []
    formats = Counter()
    for r in rows:
        p = r.get("point") if "error" not in r else None
        if hit(r["bbox"], p, r["size"]) != r["hit"]:
            raise ValueError(f"{r['id']}: recorded strict score disagrees with point")
        strict.append(p)
        p, fmt = normalize_reply(r.get("reply", "")) if "error" not in r else (None, "error")
        formats[fmt] += 1
        post.append(p)
        closed.append(None if fmt == "xml" and not r["reply"].rstrip().endswith("</points>") else p)
    return dict(strict=rates(strict, rows), posthoc=rates(post, rows),
                closed_xml=rates(closed, rows), formats=dict(formats))


def to_normalized(points: list, rows: list[dict], space: str) -> list:
    """Map native pixel coordinates from the *sent* image into 0..1000."""
    if space not in ("pixel", "normalized") or len(points) != len(rows):
        raise ValueError("Invalid coordinate space or point count")
    result = []
    for p, row in zip(points, rows, strict=True):
        if p is None:
            result.append(None)
            continue
        width, height = row["sent"] if space == "pixel" else (1000, 1000)
        if width <= 0 or height <= 0:
            raise ValueError("Invalid image dimensions")
        x, y = p
        result.append([x*1000/width, y*1000/height]
                      if 0 <= x <= width and 0 <= y <= height else None)
    return result


def agent_scores(rows: list[dict], upstream: Path, current: Path, space: str) -> tuple[dict, tuple[list, list]]:
    old, new = (to_normalized(parser_points(rows, source), rows, space)
                for source in (upstream, current))
    return dict(upstream=rates(old, rows), current=rates(new, rows)), (old, new)


def paired_hits(pairs: list[tuple[dict, dict]], a: list, b: list) -> dict:
    if len(pairs) != len(a) or len(a) != len(b) or not pairs:
        raise ValueError("Invalid paired point count")
    wins = losses = 0
    for (x, y), p, q in zip(pairs, a, b, strict=True):
        before, after = hit(x["bbox"], p, x["size"]), hit(y["bbox"], q, y["size"])
        wins += after and not before
        losses += before and not after
    n = wins + losses
    pval = min(1.0, 2*sum(math.comb(n, i) for i in range(min(wins, losses)+1))/2**n)
    return dict(won=wins, lost=losses, delta_pp=round(100*(wins-losses)/len(pairs), 2),
                mcnemar_p=pval)


def quantile(vals: list[float], q: float) -> float:
    return sorted(vals)[max(0, math.ceil(q*len(vals))-1)]


def speed_summary(rows: list[dict], expected: int = 28, warmups: int = 4) -> dict:
    if len(rows) != expected or sum(bool(r.get("warmup")) for r in rows) != warmups:
        raise ValueError("Unexpected speed sample or warm-up count")
    if any("error" in r or r.get("tokens") != 32 for r in rows):
        raise ValueError("Speed requests failed or did not produce 32 tokens")
    formal = [r for r in rows if not r["warmup"]]
    out = {"n": len(formal), "warmups": warmups}
    for key in ("ttft_ms", "tpot_ms", "e2e_ms"):
        vals = [r[key] for r in formal]
        out[key] = dict(median=round(statistics.median(vals), 3), p95=round(quantile(vals, .95), 3))
    out["decode_tps"] = round(1000/statistics.median(r["tpot_ms"] for r in formal), 2)
    return out


def speed_compare(one: list[dict], two: list[dict], expected: int = 28, warmups: int = 4) -> dict:
    summaries = [speed_summary(rows, expected, warmups) for rows in (one, two)]
    pairs = align(one, two, METADATA + ("warmup", "payload_sha256", "prompt"))
    formal = [(x, y) for x, y in pairs if not x["warmup"]]
    rng = random.Random(42)
    paired = {}
    for key in ("ttft_ms", "tpot_ms", "e2e_ms"):
        diff = [y[key]-x[key] for x, y in formal]
        boot = [statistics.median(rng.choices(diff, k=len(diff))) for _ in range(5000)]
        paired[key] = dict(tp2_faster=sum(d < 0 for d in diff),
                           median_delta=round(statistics.median(diff), 3),
                           bootstrap95=[round(quantile(boot, p), 3) for p in (.025, .975)])
    return dict(tp1=summaries[0], tp2=summaries[1], tp2_minus_tp1=paired)


def grouped(rows: list[dict]) -> dict:
    groups = defaultdict(list)
    for r in rows:
        for key in ("all", r["split"], r["category"], r["split"]+"-"+r["category"]):
            groups[key].append(r)
        if r["source"] == "windows":
            groups["windows"].append(r)
        _, _, w, h = r["bbox"]
        groups["small" if min(w/r["size"][0], h/r["size"][1]) < .02 else "large"].append(r)
    return {key: ground_scores(group) for key, group in sorted(groups.items())}


def exact_ids(rows: list[dict], expected: int, name: str) -> None:
    if len(rows) != expected:
        raise ValueError(f"{name}: expected {expected} rows, got {len(rows)}")


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def analyze(baseline: Path, experiment: Path, upstream: Path, current: Path,
            *, ground_n: int = 1272, agent_n: int = 159,
            speed_n: int = 28, warmups: int = 4) -> dict:
    old = {name: read(baseline / (name+".jsonl")) for name in FILES if name != "agent-matched-tp2"}
    new = {name: read(experiment / (name+".jsonl")) for name in FILES}
    for name in ("ground-tp2", "detail-tp2", "agent-tp2"):
        n = ground_n if name == "ground-tp2" else agent_n
        exact_ids(old[name], n, "35B "+name)
        exact_ids(new[name], n, "9B "+name)
    exact_ids(new["agent-matched-tp2"], agent_n, "9B agent-matched")

    # The model, prompt, tokenization and hence full payload hash may differ.
    # Input image identity is checked using recorded dimensions and labels.
    fields = ("id", "split", "source", "category", "size", "sent", "jpeg", "bbox")
    for name in ("ground-tp2", "detail-tp2", "agent-tp2"):
        align(old[name], new[name], fields)
    align(old["agent-tp2"], new["agent-matched-tp2"], fields)
    align(new["agent-tp2"], new["agent-matched-tp2"], fields)
    windows = [r for r in old["ground-tp2"] if r["source"] == "windows"]
    for name in ("detail-tp2", "agent-tp2"):
        align(windows, old[name], ("id", "source", "size", "bbox"))

    ground = {}
    for name in ("ground-tp2", "detail-tp2"):
        a, b = old[name], new[name]
        pairs = align(a, b, fields)
        ground[name] = {"35b": grouped(a), "9b": grouped(b), "paired": {}}
        for label, fn in (("strict", lambda r: r.get("point") if "error" not in r else None),
                          ("posthoc", lambda r: normalize_reply(r.get("reply", ""))[0]
                           if "error" not in r else None),
                          ("closed_xml", lambda r: _closed_point(r))):
            ground[name]["paired"][label] = paired_hits(
                pairs, [fn(x) for x, _ in pairs], [fn(y) for _, y in pairs])

    agents = {}
    parsed = {}
    for label, rows, space in (
        ("35b_normalized", old["agent-tp2"], "normalized"),
        ("9b_native_pixel", new["agent-tp2"], "pixel"),
        ("9b_matched_normalized", new["agent-matched-tp2"], "normalized"),
    ):
        agents[label], parsed[label] = agent_scores(rows, upstream, current, space)
    matched = align(old["agent-tp2"], new["agent-matched-tp2"], fields)
    # Parser worker output follows input order, while align sorts by ID.
    def reorder(rows, points):
        lookup = {r["id"]: p for r, p in zip(rows, points, strict=True)}
        return [lookup[x["id"]] for x, _ in matched]
    comparisons = {}
    for parser in (0, 1):
        comparisons[("upstream", "current")[parser]] = paired_hits(
            matched,
            reorder(old["agent-tp2"], parsed["35b_normalized"][parser]),
            reorder(new["agent-matched-tp2"], parsed["9b_matched_normalized"][parser]),
        )

    speed = {}
    for label, data in (("35b", old), ("9b", new)):
        speed[label] = speed_compare(data["speed-tp1"], data["speed-tp2"], speed_n, warmups)
    # Check that speed images match across models without assuming identical prompts.
    align(old["speed-tp2"], new["speed-tp2"],
          ("id", "split", "source", "category", "size", "sent", "jpeg", "warmup"))
    hashes = {
        "35b": {n: digest(baseline/(n+".jsonl")) for n in old},
        "9b": {n: digest(experiment/(n+".jsonl")) for n in new},
    }
    return dict(ground=ground, agents=agents, agent_matched_pairs=comparisons,
                speed=speed, input_sha256=hashes,
                notes={"35b": "Pikadive Qwen3.6-35B-A3B, current Windows prompt, normalized",
                       "9b_native": "MiniSkydive Qwen3.5-9B, upstream Windows pixel prompt",
                       "9b_matched": "9B with normalized prompt matched to the 35B task template",
                       "posthoc": "Offline extraction from frozen text; not live execution",
                       "speed": "Within-model TP1/TP2 matched payloads, 4 warmups then 24 measured"})


def _closed_point(row: dict):
    if "error" in row:
        return None
    point, form = normalize_reply(row.get("reply", ""))
    if form == "xml" and not row["reply"].rstrip().endswith("</points>"):
        return None
    return point


def markdown(report: dict) -> str:
    lines = [
        "# ScreenSpot-v2 静态定位与测速对照", "",
        "本地冻结记录的离线复核。35B 使用 Pikadive 的 Qwen3.6-35B-A3B，"
        "9B 使用原版 MiniSkydive 的 Qwen3.5-9B。模型、提示与解析器均可能影响结果。", "",
        "## 全量定位", "",
        "| 口径 | 35B 命中 / 总数 | 9B 命中 / 总数 |", "|---|---:|---:|",
    ]
    for name in ("ground-tp2", "detail-tp2"):
        for key, title in (("strict", "原始 click 严格评分"), ("posthoc", "事后单点提取"),
                           ("closed_xml", "排除未闭合 XML")):
            a, b = (report["ground"][name][model]["all"][key] for model in ("35b", "9b"))
            lines.append(f"| {name} · {title} | {a['hits']}/{a['n']} ({a['pct']}%) "
                         f"| {b['hits']}/{b['n']} ({b['pct']}%) |")
    lines += [
        "", "严格分使用原测量脚本记录的点。事后提取使用同一套坐标对或单点 XML 规则，"
        "未闭合 XML 的敏感性分析仍保留全部题目作分母。各子组、格式数、"
        "Wilson 区间与配对差见 STATIC.json。格式不合法和请求错误均计错。", "",
        "## Windows 首步", "",
        "| 输出来源 | 原版解析器命中 | 当前解析器命中 |", "|---|---:|---:|",
    ]
    for name, label in (("35b_normalized", "35B · 归一化提示"),
                        ("9b_native_pixel", "9B · 原版像素提示"),
                        ("9b_matched_normalized", "9B · 匹配归一化提示")):
        a, b = (report["agents"][name][key] for key in ("upstream", "current"))
        lines.append(f"| {label} | {a['hits']}/{a['n']} ({a['pct']}%) "
                     f"| {b['hits']}/{b['n']} ({b['pct']}%) |")
    lines += [
        "", "两套解析器均只回放首行左键点击。9B 原版像素坐标按发送图尺寸映射回原图；"
        "归一化坐标按每轴 0–1000 映射。跨模型主对照使用匹配归一化提示，"
        "原版像素提示单列。系统提示与完整请求哈希可能不同，"
        "原始图尺寸、发送尺寸、JPEG 质量、标注和题号已逐题核对。"
        "回放衡量解析与落框，尚未验证实际鼠标执行。", "",
        "## 流式测速", "",
        "| 模型 / 配置 | 首字中位 / P95 (ms) | 后续 token 中位 (ms) "
        "| 解码 token/s | 总时长中位 / P95 (ms) |", "|---|---:|---:|---:|---:|",
    ]
    for model in ("35b", "9b"):
        for tp in ("tp1", "tp2"):
            s = report["speed"][model][tp]
            first, tok, total = (s[k] for k in ("ttft_ms", "tpot_ms", "e2e_ms"))
            lines.append(f"| {model} / {tp} | {first['median']} / {first['p95']} "
                         f"| {tok['median']} | {s['decode_tps']} | {total['median']} / {total['p95']} |")
    lines += [
        "", "各配置先预热 4 次，再统计 24 次固定 32-token 请求。"
        "同模型的 TP1/TP2 核对请求哈希和输入 token，配对差及重采样区间见 JSON。"
        "模型间提示、分词和引擎配置可能不同，首字及总时长不可全部归因于模型规模。"
        "测量不含桌面抓帧和 SSH，顺序运行可能受负载影响。", "",
        "本实验测静态截图及服务请求，不能替代连续任务或完整桌面操作评测。",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, default=HERE/"results")
    parser.add_argument("--input", type=Path, default=HERE/"round3/static9")
    parser.add_argument("--upstream-src", type=Path, default=DEFAULT_UPSTREAM/"src")
    parser.add_argument("--current-src", type=Path, default=PROJECT/"src")
    args = parser.parse_args()
    report = analyze(args.baseline, args.input, args.upstream_src, args.current_src)
    args.input.mkdir(parents=True, exist_ok=True)
    (args.input/"STATIC.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
    (args.input/"STATIC.zh-CN.md").write_text(markdown(report), encoding="utf8")
    print(f"Static comparison written to {args.input}")


if __name__ == "__main__":
    main()
