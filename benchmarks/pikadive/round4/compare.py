"""Compare frozen Pikadive scores with Appendix C. No model or GPU needed."""
from pathlib import Path
from html import escape
import csv
import json
import sys

OUT = Path(__file__).resolve().parent
ROOT = OUT.parent
sys.path.insert(0, str(ROOT))
from arena_games import GAMES, validate_export  # noqa: E402

PAPER = "https://arxiv.org/pdf/2612.35593v1"
AUTHOR_35B = 34.0  # Appendix C, final paragraph before Table 11, p. 21
BASELINE = 27.8


def load_scores():
    rows = json.loads((ROOT / "round2/summary.json").read_bytes())["rows"]
    assert len(rows) == 13 and {r["id"] for r in rows} == set(GAMES)
    results = []
    for row in rows:
        name, run = row["id"], row.get("after")
        assert GAMES[name].code == row["code"]
        if GAMES[name].music:
            assert not run
            results.append((row["code"], row["title"], None, [], ""))
            continue
        path = ROOT / run["artifact"]
        assert path.parent == ROOT / "round2/release"
        item = validate_export(name, json.loads(path.read_bytes()))
        assert item["score"] == run["score"] and 0 <= item["score"] <= 1000
        results.append((row["code"], row["title"], item["score"], item["points"], "../" + run["artifact"]))
    return results


def main():
    rows = load_scores()
    scores = [s for _, _, s, *_ in rows if s is not None]
    count, total = len(scores), sum(scores)
    assert count == 11
    measured, floor = total / count, total / len(rows)
    with (OUT / "35B.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["编号", "任务", "Pikadive 35B 实测", "MiniSkydive 35B 作者分项",
                          "Pikadive 原始分轮得分", "本地文件"])
        for code, title, value, points, source in rows:
            writer.writerow([code, title, value, "未披露", " / ".join(map(str, points)), source])
        writer.writerow(["", "本地有效项目均分（11 项）", round(measured, 2), "", "", ""])
        writer.writerow(["", "本地 13 项下界（缺测两项假设为零）", round(floor, 2), "", "", ""])
        writer.writerow(["", "作者报告总体均分", "", AUTHOR_35B, "", PAPER + "#page=21"])
    body = []
    for code, title, value, points, path in rows:
        score = "缺测" if value is None else str(value)
        link = (f'<a href="{escape(path)}">{" · ".join(map(str, points))}</a>'
                if path else "仅无声诊断")
        body.append(f'<tr><td>{escape(code)}</td><th scope="row">{escape(title)}</th>'
                    f'<td><b>{score}</b></td><td class="dim">未披露</td><td>{link}</td></tr>')
    html = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pikadive · 两套 35B 系统的 Arena 对照</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f8f3e8;color:#322518;font:16px/1.68 system-ui,"Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}}
main{{width:min(1010px,94vw);margin:28px auto 56px}}header,section{{padding:clamp(16px,3vw,32px);border-radius:18px}}
header{{background:#342218;color:#fff9ec;border-bottom:5px solid #f0b700}}section{{background:#fffdf8;border:1px solid #e9dcc0;margin-top:16px}}
h1,h2,p{{margin:0 0 .5em}}h1{{font-size:clamp(24px,4.2vw,40px);line-height:1.25}}h2{{font-size:21px}}
.tag{{color:#ffcf31;font-weight:750;letter-spacing:1.5px;font-size:14px;margin-bottom:9px}}
a{{color:#804611;text-underline-offset:4px}}.dim,small{{color:#725f48}}.big{{font-size:32px;line-height:1.25;color:#ffdc61}}
.line{{display:grid;grid-template-columns:minmax(166px,26%) 1fr 62px;gap:14px;align-items:center;margin:13px 0}}
.track{{height:18px;background:#f1e9db;border-radius:4px}}.bar{{display:block;height:100%;border-radius:4px;background:#edb51a}}
.line strong{{text-align:right;font-size:19px}}.scroll{{overflow:auto}}table{{width:100%;font-size:14px;border-collapse:collapse;white-space:nowrap}}
th,td{{padding:10px 9px;text-align:left;border-bottom:1px solid #eee3cd}}thead th{{background:#ffe5a1}}
tbody th{{font-weight:500}}tbody tr:nth-child(even){{background:#fffaed}}td a{{color:#654c37;text-decoration-color:#d2bc99}}
footer{{padding:18px;font-size:14px}}.note{{margin-top:18px;border-left:4px solid #eab22b;padding-left:14px}}
@media(max-width:620px){{.line{{grid-template-columns:1fr auto;gap:4px}}.track{{grid-row:2;grid-column:1/3}}body{{font-size:14px}}.big{{font-size:26px}}.scroll::after{{content:"左右滑动查看全部列";color:#7c6749}}}}
</style>
<main><header><div class="tag">PIKADIVE　/　SKYDIVE-ARENA</div><h1>两套 35B 系统的公开成绩与本地实测</h1>
<p>作者 MiniSkydive 用 Qwen3.5-35B-A3B，本地 Pikadive 用 Qwen3.6-35B-A3B。</p>
<div class="big"><b>{floor:.2f}</b> 对 <b>{AUTHOR_35B:.1f}</b></div>
<p>左侧是本地成绩的保守下界，右侧是作者报告均分。按此估算相差 {floor - AUTHOR_35B:.2f} 分，约为作者的 {floor / AUTHOR_35B:.2f} 倍。</p>
</header>
<section><h2>按 13 项等权计算</h2>
<p>本地统一实时组有 {count} 项通过导出校验，合计 {total:,} 分，实测均分 <b>{measured:.2f}</b>。两项音乐任务缺少完整音频输入。假定这两项都得零分，按 13 项折算为 {total:,} ÷ 13 = {floor:.2f}。</p>
<div class="line"><span>Pikadive · 估算下界</span><div class="track"><i class="bar" style="width:{floor:.4f}%"></i></div><strong>{floor:.2f}</strong></div>
<div class="line"><span>MiniSkydive · 论文</span><div class="track"><i class="bar" style="width:{AUTHOR_35B}%;background:#865032"></i></div><strong>{AUTHOR_35B:.1f}</strong></div>
<div class="line"><span>作者轮次基线 · 论文</span><div class="track"><i class="bar" style="width:{BASELINE}%;background:#b8a186"></i></div><strong>{BASELINE:.1f}</strong></div>
<small>条形图显示 0–100 分区间。每项满分 1,000。作者在附录 C 报告了 35B 总体均分，未列出该组每项的原始记录。</small>
<p class="note">本地用 2 张 A800 80GB 和 vLLM。论文说明本地开源模型使用 H800，未单列这组的卡数、并行度或推理配置。模型版本、执行环境和策略都有差别，因此无法把分差归因于单个改动。</p>
</section>
<section><h2>逐项结果</h2><p class="dim">采用已冻结的 35B 统一实时组，保留有效零分。点击各轮分数可打开原始导出。</p>
<div class="scroll" tabindex="0"><table><thead><tr><th>编号</th><th>任务</th><th>Pikadive</th><th>作者 35B</th><th>Pikadive 各轮得分</th></tr></thead><tbody>{''.join(body)}</tbody></table></div>
<p class="note">论文表 9 中的 453.0 来自 DeepSeek-V4.1-Flash 主实验。此前的 523.55 是这组主实验取相同 11 项后的均分。两者均不用于本次 35B 对照。</p>
</section>
<footer><a href="{PAPER}#page=21">作者报告附录 C · 35B 均分</a>　<a href="{PAPER}#page=8">评测口径与硬件</a>　<a href="{PAPER}#page=20">表 9 · 主实验</a>　<a href="35B.csv">下载明细</a>　<a href="../round2/REPORT.zh-CN.md">本地运行条件</a></footer>
</main></html>"""
    (OUT / "Pikadive-35B.html").write_text(html, encoding="utf8")
    print(f"{count} exports, total {total}, measured {measured:.2f}, lower bound {floor:.2f}")


if __name__ == "__main__":
    main()
