"""Build the offline release from verified live runs with separate evidence."""

from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
from collections import Counter
from html import escape
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import live_review

NOTES = {
    "A1": ("实时模式", "固定难度练习共五轮，答对两轮。片中为第一轮，52 是单轮加分。"),
    "A2": ("实时模式", "模型根据画面自行画桥。落水一次，鱼 0/9，最终到家。"),
    "B1": (
        "实时模式 · 画面记忆",
        "在语音起点保留画面，模型对照候选图自己选择，答对 3/3。",
    ),
    "B2": (
        "快速模式 · 声音比较",
        "工具提供现场声音和首段的整体相似度，模型判断是否放烟花。命中 3/3，无误触。",
    ),
    "B3": (
        "快速模式 · 视觉提示",
        "绿色提示出现时，模型比较相邻画面选择音效。命中 5/5，无误按。剪去了开场等待。",
    ),
    "C1": ("实时模式", "模型连续打印 6 张，听到停令后 1.47 秒停下，没有多印。"),
    "C2": ("实时模式", "完成 4/4 个步骤，跟进临时改口并保留搭档的修改。"),
    "D1": ("快速模式 · 画面记忆", "模型主动保存订单画面，分拣 4/4，派送 3/3。"),
    "D2": (
        "实时模式 · 35B 选灯",
        "视觉工具列出圆形灯的颜色和位置，模型选择要点击的灯。3 项排期要求全满足。",
    ),
    "E1": (
        "快速模式 · 视觉反应",
        "工具定位当前活动列，模型读取画面上的键标并选择按键。命中 19/19，无多按。此局检验视觉反应。",
    ),
    "E2": (
        "快速模式 · 表格输入",
        "模型指定单元格地址和数值，工具按画面网格定位。数据 6/6，临时修改 1/1。",
    ),
    "E3": (
        "快速模式 · 目标跟随",
        "模型根据口令选行或松开，视觉工具跟随所选行。覆盖、放行均为 100%。",
    ),
    "E4": (
        "快速模式 · 机械臂控制",
        "模型按屏幕上的物体和分拣规则逐件规划按键，工具跟踪所选物体。分拣 3/3。",
    ),
}


def record(path):
    return json.loads(path.read_text(encoding="utf8"))


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")


def readlines(path):
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf8").splitlines()
        if line.startswith("{")
    ]


def build(src: Path, out: Path):
    counts = Counter()
    attempts = []
    successes = {}
    server = record(src / "receipts.json")
    receipts = {
        (x["session"], x["serial"]): x
        for x in readlines(src / "inference.jsonl")
        if "serial" in x
    }
    for trace in src.glob("*/trace.jsonl"):
        folder = trace.parent
        parts = re.fullmatch(r"([a-z]+)(\d+)", folder.name)
        if not parts:
            continue
        name, num = parts.groups()
        counts[name] += 1
        events = readlines(trace)
        session = next(e for e in events if e["type"] == "session")
        assert session["model"] == "Qwen3.6-35B-A3B"
        m = record(folder / "meta.json") if (folder / "meta.json").exists() else {}
        state = "通过" if m.get("accepted") else "未通过" if m else "超时，无导出"
        attempts.append([name, int(num), state, m.get("score", ""), session["session"]])
        if not m.get("accepted"):
            continue
        assert session["session"] == m["session"] and m["game"] == name
        assert name not in successes
        active = m["session"]
        matched = 0
        for e in events:
            if e["type"] == "panel-session":
                active = e["session"]
            if e["type"] in ("decision", "panel-decision"):
                sr = receipts[active, e["serial"]]
                assert sr["ms"] == e["remote_ms"] and sr["n"] == len(e["answer"])
                matched += 1
        primary = server.get(m["session"], {})
        assert primary.get("fast_actions", 0) > 0 or matched > 0
        successes[name] = (m, folder, primary, matched)
    assert (
        len(successes) == 13
        and len({i[0]["session"] for i in successes.values()}) == 13
    )
    for f in out.glob("*.evidence.json"):
        e = record(f)
        if "recording" in e:
            e["recording"] = successes[e["metadata"]["game"]][1].name
            save(f, e)
    live_review.build(out, src, out)
    index = record(out / "index.json")
    assert len(index["items"]) == 13 and not index["excluded"]
    with (out / "attempts.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["任务", "录制序号", "结果", "分数（A1 为选中单轮加分）", "会话"])
        w.writerows(sorted(attempts))
    page = (out / "index.html").read_text(encoding="utf8")
    audio = out / "audio"
    audio.mkdir(exist_ok=True)
    assets = [out / "index.html", out / "index.json", out / "attempts.csv"]
    public: dict[str, dict] = {}
    for item in index["items"]:
        c = item["code"]
        movie = out / item["video"]
        evidence = record(out / item["evidence"])
        g = evidence["metadata"]["game"]
        m, folder, primary, matched = successes[g]
        assert m["session"] == item["session"]
        mode, note = NOTES[c]
        item.update(policy=mode, description=note, attempts=counts[g])
        public[c] = {
            "session": m["session"],
            "attempt": folder.name,
            "mode": mode,
            "detail": note,
            "attempts": counts[g],
            "inference_receipts_matched": matched,
            "standard_server_session": primary,
            "checksums": {
                n: live_review.digest(folder / n)
                for n in ("arena.json", "trace.jsonl", "raw.webm", "prompt.txt")
            },
        }
        if c not in ("B2", "E1"):
            public[c]["task_prompt"] = (folder / "prompt.txt").read_text(
                encoding="utf8"
            )
            tr = readlines(folder / "trace.jsonl")
            public[c]["runtime"] = [
                e for e in tr if e["type"] in ("policy", "panel-session", "memory")
            ]
            public[c]["model_commands"] = [
                {
                    k: e[k]
                    for k in ("serial", "frame", "answer", "latency_ms", "remote_ms")
                    if k in e
                }
                for e in tr
                if e["type"] in ("decision", "panel-decision")
                and len(e["answer"]) < 75
                and re.match(
                    r"^(?:[0-9a-zA-Z ]{1,32}|(?:click|press|drag|move|type|cell|fill) [^\\n]{1,60})$",
                    e["answer"],
                )
            ]
        ref = f"<h2>{escape(item['title'])}</h2><p>{escape(item['english'])}</p>"
        if ref not in page:
            raise ValueError(c)
        page = page.replace(
            ref,
            ref
            + f'<p class="mode">{mode} · 第 {counts[g]} 次录制</p><p class="fact">{note}</p>',
        )
        alt = audio / (c + ".m4a")
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(movie),
                "-map",
                "0:a:1",
                "-c:a",
                "copy",
                str(alt),
            ],
            check=True,
        )
        assets.extend(
            [
                movie,
                out / item["evidence"],
                out / item["subtitles"],
                out / item["cover"],
                alt,
            ]
        )
    save(out / "index.json", index)
    save(out / "provenance.json", public)
    assets.append(out / "provenance.json")
    page = page.replace(
        "三仙归洞按单轮判定，其余按单关判定。精选片段不能用于推算整体通过率。",
        f"全部为 L1，三仙归洞展示一轮，其余展示一关。共录制 {len(attempts)} 次。快速模式使用同一 35B 模型和各任务的工具，详情见卡片。精选结果不代表首试通过率。音乐任务仅保留讲解和不含谱面的画面。",
    )
    page = page.replace(
        "</header>",
        '<nav><a href="attempts.csv">全部录制记录</a><a href="provenance.json">模型与工具记录</a><a href="index.json">验收清单</a></nav></header>',
    )
    page = page.split("<video controls")[0] + Path(__file__).with_name(
        "live_player.html"
    ).read_text(encoding="utf8")
    page = page.replace(
        "</style>",
        ".mode{color:#ffda65;font-size:13px;margin:12px 0 7px}.fact{font-size:14px;margin-bottom:8px;min-height:70px}nav{display:flex;gap:20px;margin-top:14px}html{background:#10151f}article{display:flex;flex-direction:column}article section{display:flex;flex-direction:column;flex:1}article section b{margin-top:auto}article section span.time{display:block;text-align:right;margin-top:-21px;line-height:21px}.cover span{top:10px;left:auto;right:10px;bottom:auto}.mode{line-height:1.4}article footer{margin-top:12px}h2{margin-bottom:2px}</style>",
    )
    (out / "index.html").write_text(page, encoding="utf8")
    hashes = out / "SHA256SUMS.txt"
    hashes.write_text(
        "".join(
            live_review.digest(a) + "  " + a.relative_to(out).as_posix() + "\n"
            for a in assets
        ),
        encoding="utf8",
        newline="\n",
    )
    assets.append(hashes)
    archive = out.with_suffix(".zip")
    with ZipFile(archive, "w") as z:
        for a in assets:
            z.write(
                a,
                out.name + "/" + a.relative_to(out).as_posix(),
                compress_type=ZIP_STORED
                if a.suffix in (".m4a", ".mp4", ".jpg")
                else ZIP_DEFLATED,
            )
    with ZipFile(archive) as z:
        assert z.testzip() is None
    print(
        "Release",
        len(assets),
        "files",
        len(attempts),
        "attempts",
        sum(x["duration"] for x in index["items"]),
        "seconds",
        archive.stat().st_size,
        "bytes",
        sum(x["inference_receipts_matched"] for x in public.values()),
        "verified model decisions",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("src", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    build(a.src.resolve(), a.output.resolve())
