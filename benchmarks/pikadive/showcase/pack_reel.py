"""Create two offline ten-video collections, keeping replay and assisted provenance."""

from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path

from render_reel import ROOT, read

ABOUT = """Pikadive / Arena

解压整个目录，再用 Edge 或 Chrome 打开 index.html。在播放页选择中文或 English。
也可直接打开 MP4，用支持多音轨的播放器切换配音。中英双语字幕已压入视频。
subtitles 是可编辑的 SRT 字幕，reports 是对应的单关或单轮判定，audio 为播放页的英文音轨副本。
视频没有采集系统或麦克风声音。海报、选图和打印的指令来自 Arena 双语语音库，
按实录事件时间放置，部分原声裁掉了静音。其余旁白使用 Windows 本机语音合成。

“35B 操作回放”按既有 Pikadive 35B 输入日志重放。成绩以本次画面和 Arena 复判为准。
“35B 单局实录”是 35B 在隔离窗口中使用补充任务提示完成的练习。原始英文附加指令见对应报告。
“辅助练习”由脚本根据可见画面或实际语音完成，不能计入 35B 独立成绩。
浮动语音框与中英文字幕在后期加入。标有“指令配音”和“同步解说”的台词为演示旁白，非现场模型回答。
波形取自中文声轨，原生任务语音按事件时间对齐。静音视觉练习 B2、E1 仅保留普通解说，
不含曲目。B2 命中 2/3，未通过。E1 隐藏键位。两项均不属于正式模型测试。
三仙归洞按小轮的 correct 判定，其他项目按单关的 pass 和 voided 判定。精选成功样本不代表整套通过率。
编号沿用总片库，便于在不同选集对应文件。A1 同等级的两条是不同题目，
06 和 14 属于不同实验对同一海报关卡的操作回放，14 原始 872 分，回放 871 分。

Pikadive 基于 MiG-NJU/MiniSkydive。场景和内置任务指令来自 SkyDive-Arena。
https://github.com/MiG-NJU/MiniSkydive
"""


def archive(dest, mode, rows):
    model_only = mode == "35B"
    rows = [
        s
        for s in rows
        if ((s.get("live") or s["replay"]) if model_only else int(s["number"]) <= 10)
    ]
    assert len(rows) == 10
    js = json.dumps(rows, indent=2, ensure_ascii=False)
    template = (
        Path(__file__)
        .with_name(
            "dialogue.template.html"
            if rows[0].get("dialogue")
            else "gallery.template.html"
        )
        .read_text(encoding="utf-8")
        .replace("全部 22", "精选 10")
    )
    if model_only:
        template = template.replace('<button data-mode="best">精选 10</button>', "")
        template = template.replace('<button data-mode="assist">辅助练习</button>', "")
        template = template.replace(
            "tab('best');language(false);", "tab('model');language(false);"
        )
    html = template.replace("__ITEMS__", js.replace("<", r"\u003c"))
    target = dest.parent / ("Pikadive-" + mode + "-10.zip")
    description = (
        "35B 成功记录 · 1 条单局实录和 9 条操作回放\n"
        if model_only
        else "精选 10 条 · 1 条 35B 单局实录、5 条 35B 操作回放和 4 条辅助练习\n"
    )
    with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as z:
        z.writestr("index.html", html)
        z.writestr("manifest.json", js)
        z.writestr("说明.txt", ("\ufeff" + description + "\n" + ABOUT).encode("utf-8"))
        z.writestr(
            "SHA256SUMS.txt",
            "".join(r["sha256"] + "  " + r["filename"] + "\n" for r in rows),
        )
        for name in ["LICENSE", "THIRD_PARTY_NOTICES.md"]:
            z.write(ROOT / name, name)
        for row in rows:
            tag = row["tag"]
            for name in [
                row["filename"],
                f"audio/{tag}.m4a",
                f"reports/{tag}.json",
                f"subtitles/{tag}.srt",
                f"posters/{tag}.jpg",
            ]:
                z.write(dest / name, name)
    with zipfile.ZipFile(target) as z:
        assert z.testzip() is None
        assert len([n for n in z.namelist() if n.endswith(".mp4")]) == 10
        assert "__ITEMS__" not in z.read("index.html").decode("utf-8")
        for r in rows:
            assert hashlib.sha256(z.read(r["filename"])).hexdigest() == r["sha256"]
    print(
        target.name,
        target.stat().st_size,
        round(sum(r["duration"] for r in rows), 3),
        "s",
        sum(r["captions"] for r in rows),
        "cues",
        flush=True,
    )


def full_set(dest, rows):
    target = dest.parent / "Pikadive-Arena-22.zip"
    names = [
        "index.html",
        "manifest.json",
        "说明.txt",
        "SHA256SUMS.txt",
        "LICENSE",
        "THIRD_PARTY_NOTICES.md",
    ]
    for row in rows:
        tag = row["tag"]
        names.extend(
            [
                row["filename"],
                f"audio/{tag}.m4a",
                f"reports/{tag}.json",
                f"subtitles/{tag}.srt",
                f"posters/{tag}.jpg",
            ]
        )
    assert len({s["code"] for s in rows}) == 13
    with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as z:
        for name in names:
            z.write(dest / name, name)
    with zipfile.ZipFile(target) as z:
        assert z.testzip() is None
        for item in rows:
            assert (
                hashlib.sha256(z.read(item["filename"])).hexdigest() == item["sha256"]
            )
        print(target.name, len(rows), "files", target.stat().st_size, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    dest = parser.parse_args().dest.resolve()
    rows = read(dest / "manifest.json")
    (dest / "说明.txt").write_text(ABOUT, encoding="utf-8-sig")
    for name in ["LICENSE", "THIRD_PARTY_NOTICES.md"]:
        (dest / name).write_bytes((ROOT / name).read_bytes())
    archive(dest, "Highlights", rows)
    archive(dest, "35B", rows)
    if len(rows) == 22:
        full_set(dest, rows)


if __name__ == "__main__":
    main()
