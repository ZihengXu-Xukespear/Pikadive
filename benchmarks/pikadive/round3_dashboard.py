"""Render an offline Chinese dashboard from the Round 3 comparison JSON files."""
from __future__ import annotations

import argparse
import json
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent


def esc(value):
    return escape(str(value), quote=True)


def number(value, suffix=""):
    return "" if value is None else esc(value) + suffix


def table(headers, rows):
    head = "".join(f'<th scope="col">{esc(h)}</th>' for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{v}</td>" for v in row) + "</tr>" for row in rows)
    return f'<div class="scroll" tabindex="0"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def render(arena, static):
    def run_score(row, key):
        run = row.get("runs", {}).get(key, {})
        return number(run.get("score")) if run.get("status") == "valid" else ""

    main = arena.get("common", {})
    guard = arena.get("guard_common", {})
    sections = []
    for label, key, group in (("35B 统一实时 · 均分", "after", main),
                              ("9B 原版适配 · 均分", "upstream9", main),
                              ("35B 普通补测 · 均分", "supplement", guard)):
        avg = group.get("means", {}).get(key)
        n = len(group.get("tasks", []))
        sections.append(f'<div class="stat"><span>{esc(label)}</span><strong>'
                        f'{format(avg, ".2f") if avg is not None else "—"}<small> · {n} 项</small></strong></div>')
    arena_rows = []
    for r in arena["rows"]:
        vals = [""] * 5 if r.get("excluded") else [
            run_score(r, "after"), run_score(r, "upstream9"), run_score(r, "supplement"),
            number(r.get("mini")), number(r.get("skydive"))]
        arena_rows.append([esc(r["code"]), esc(r["title"]), *vals])

    means = []
    for label, group in (("统一实时与 9B", main), ("换关保护共同项目", guard)):
        tasks = group.get("tasks", [])
        values = group.get("means", {})
        means.append([esc(label), esc(", ".join(tasks)) if tasks else "暂无",
                      number(values.get("after", values.get("supplement"))),
                      number(values.get("upstream9")), number(values.get("mini")),
                      number(values.get("skydive"))])

    def rate_cell(rate):
        if not rate or rate.get("n") is None:
            return ""
        return f'{number(rate.get("hits"))} / {number(rate["n"])} · {number(rate.get("pct"), "%")}'

    ground = []
    for dataset, label in (("ground-tp2", "全量定位"), ("detail-tp2", "Windows 细节定位")):
        group = static.get("ground", {}).get(dataset, {})
        for mode, title in (("strict", "原始严格评分"), ("posthoc", "事后单点提取"),
                            ("closed_xml", "排除未闭合 XML")):
            ground.append([esc(label), esc(title), *(rate_cell(group.get(model, {}).get("all", {}).get(mode))
                                                   for model in ("35b", "9b"))])
    agents = []
    for key, label in (("35b_normalized", "35B 归一化"), ("9b_native_pixel", "9B 原版像素"),
                       ("9b_matched_normalized", "9B 匹配归一化")):
        group = static.get("agents", {}).get(key, {})
        agents.append([esc(label), rate_cell(group.get("upstream")), rate_cell(group.get("current"))])

    speeds = []
    for model in ("35b", "9b"):
        for tp in ("tp1", "tp2"):
            group = static.get("speed", {}).get(model, {}).get(tp, {})
            def metric(key):
                m = group.get(key, {})
                return f'{number(m.get("median"))} / {number(m.get("p95"))}' if m else ""
            speeds.append([esc(model.upper()), esc(tp.upper()), number(group.get("n")),
                           number(group.get("warmups")), metric("ttft_ms"), metric("tpot_ms"),
                           number(group.get("decode_tps")), metric("e2e_ms")])

    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pikadive · 9B 对照</title><style>
*{{box-sizing:border-box}}body{{margin:0;background:#fff8e5;color:#392719;font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif}}
main{{max-width:1180px;margin:auto;padding:clamp(14px,3vw,38px)}}header{{background:#402819;color:#fff5d4;border-radius:18px;padding:clamp(20px,4vw,42px);border-bottom:5px solid #efbb32}}
h1,h2,h3,p{{margin:0 0 .65em}}h1{{font-size:clamp(28px,5vw,52px);line-height:1.15}}h2{{font-size:clamp(21px,3vw,28px)}}.tag{{color:#ffd46d;font-weight:700;letter-spacing:.08em}}
section{{background:#fffdf5;border:1px solid #e8d7a7;border-radius:15px;margin-top:18px;padding:clamp(14px,2.5vw,26px)}}
.stats{{display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:10px;margin-top:15px}}.stat{{background:#ffefb4;border:1px solid #e9c65b;border-radius:12px;padding:12px 15px}}.stat strong{{display:block;font-size:27px;line-height:1.4}}small,.muted{{color:#715a3f}}small{{font-size:13px;font-weight:500}}
.scroll{{overflow-x:auto;margin:10px 0;outline-offset:3px}}table{{border-collapse:collapse;width:100%;white-space:nowrap;font-variant-numeric:tabular-nums}}th,td{{text-align:left;padding:9px 11px;border-bottom:1px solid #e8dcb8}}th{{background:#f6df91;color:#402819}}tbody tr:nth-child(even){{background:#fff6d9}}li{{margin-bottom:.4em}}ul{{padding-left:1.4em;margin:.4em 0}}footer{{padding:18px 2px;color:#715a3f}}
@media(max-width:560px){{
  .stats .stat:last-child{{grid-column:1/-1}}
  .stat strong{{font-size:24px}}
  .scroll{{font-size:13px}}
  th,td{{padding:8px 5px}}
  .scroll::after{{content:"左右滑动查看完整表格";display:block;color:#775a3a;font-size:12px;padding-top:5px}}
}}
</style></head><body><main>
<header><div class="tag">PIKADIVE · 离线实验结果</div><h1>9B 与 35B 对照</h1>
<p>Skydive-Arena 任务得分 · ScreenSpot-v2 定位 · 双 A800 推理测速</p>
<p>9B 使用新拉取的原版仓库、归一化配置、单次复核上限 256 token、远程适配和换关保护。35B 主列使用上一轮统一实时策略。</p></header>
<div class="stats">{''.join(sections)}</div>
<section><h2>Arena 连续任务</h2><p class="muted">35B 补测独立列出。B1、C1 首次未跑满五关，9B 计入首次有效补跑。B2、E1 无完整音频输入，留空。Mini 与 Skydive 引用论文成绩。</p>
{table(["编号", "项目", "35B 统一实时", "9B 原版适配", "35B 补测", "Mini 论文", "Skydive 论文"], arena_rows)}
<h3>同任务等权均分</h3><p class="muted">仅纳入两侧均有效且版本、类型、种子一致的项目。主对比包含策略差异。</p>
{table(["比较", "共同项目", "35B", "9B", "Mini 论文", "Skydive 论文"], means)}</section>
<section><h2>静态视觉定位</h2><p class="muted">显示命中数 / 总数及命中率。事后提取允许从模型文本提取单点，严格评分采用原始记录。</p>
{table(["数据", "评分口径", "35B", "9B"], ground)}
<h3>Windows 首步解析回放</h3><p class="muted">原版像素坐标按发送图尺寸映射。归一化提示使用 0–1000 坐标。回放不代表真实点击成功。</p>
{table(["输出来源", "原版解析器", "当前解析器"], agents)}</section>
<section><h2>vLLM 推理速度</h2><p class="muted">时间单位为毫秒，斜线两侧为中位数 / P95。TP1、TP2 分别表示一张和两张 GPU。</p>
{table(["模型", "配置", "测量数", "预热数", "首字", "后续 token", "解码 token/s", "总时长"], speeds)}</section>
<section><h2>解读限制</h2><ul><li>模型、提示、解析器和运行策略可能同时变化，不能将分差全部归因于模型。</li>
<li>论文数据来自外部报告，未在本机复跑。不同策略不按单项最高分拼接。</li>
<li>静态定位和服务测速不能代替连续任务。测速不包含桌面抓帧与远程传输，顺序运行可能受负载影响。</li>
<li>音乐项目未计入；零分为有效成绩，空白表示缺测、无效或排除。</li></ul></section>
<footer>数据来源 ARENA.json · STATIC.json</footer></main></body></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arena", type=Path, default=HERE / "round3/ARENA.json")
    parser.add_argument("--static", type=Path, default=HERE / "round3/static9/STATIC.json")
    parser.add_argument("--output", type=Path, default=HERE / "round3/Pikadive-9B.html")
    args = parser.parse_args()
    arena, static = (json.loads(p.read_text(encoding="utf8")) for p in (args.arena, args.static))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(render(arena, static), encoding="utf8")
    print(args.output)


if __name__ == "__main__":
    main()
