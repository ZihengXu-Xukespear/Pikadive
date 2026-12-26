"""Offline tests using synthetic records and isolated temporary parser packages."""
import json
from pathlib import Path

import compare_static9 as compare
import pytest


def fake_parser(root: Path, function_style: bool) -> Path:
    package = root / "skydive_agent/actions"
    package.mkdir(parents=True)
    (package.parent / "__init__.py").write_text("", encoding="utf8")
    (package / "__init__.py").write_text("", encoding="utf8")
    source = """
from types import SimpleNamespace
import re
def parse_action_line(line):
    m = re.fullmatch(r"click (\\d+) (\\d+)", line)
"""
    if function_style:
        source += '    if not m: m = re.fullmatch(r"click\\((\\d+),(\\d+)\\)", line)\n'
    source += """
    return SimpleNamespace(verb="click", args={"x": int(m[1]), "y": int(m[2])}) if m else None
"""
    (package / "parser.py").write_text(source, encoding="utf8")
    return root


def write_rows(path, rows):
    path.write_text("".join(json.dumps(r)+"\n" for r in rows), encoding="utf8")


def row(id="desktop-000", **kwargs):
    return dict(id=id, split="desktop", source="windows", category="icon", size=[100, 100],
                sent=[100, 100], jpeg=58, bbox=[40, 40, 20, 20], **kwargs)


def test_pixel_mapping_and_parser_isolation(tmp_path):
    upstream = fake_parser(tmp_path / "old", False)
    current = fake_parser(tmp_path / "new", True)
    rows = [row(reply="click 50 50"), row("desktop-001", reply="click(50,50)"),
            row("desktop-002", reply="click 50 50", error="timeout")]
    scores, (old, new) = compare.agent_scores(rows, upstream, current, "pixel")
    assert old == [[500, 500], None, None]
    assert new == [[500, 500], [500, 500], None]
    assert scores["upstream"]["hits"] == 1 and scores["current"]["hits"] == 2
    assert compare.to_normalized([[101, 50]], rows[:1], "pixel") == [None]
    assert compare.to_normalized([[500, 500]], rows[:1], "normalized") == [[500, 500]]


def test_mismatched_metadata_and_failed_speed_are_rejected():
    with pytest.raises(ValueError, match="sent"):
        compare.align([row()], [dict(row(), sent=[99, 100])], ("sent",))
    with pytest.raises(ValueError, match="IDs"):
        compare.align([row()], [row("desktop-001")], ("id",))
    with pytest.raises(ValueError, match="Speed requests"):
        compare.speed_summary([row(error="timeout", warmup=True)], expected=1, warmups=1)
    assert compare.paired_hits([(row(), row())], [None], [[500, 500]])["won"] == 1


def test_complete_report_uses_temporary_inputs(tmp_path):
    old, new = tmp_path / "baseline", tmp_path / "experiment"
    old.mkdir()
    new.mkdir()
    upstream = fake_parser(tmp_path / "upstream", False)
    current = fake_parser(tmp_path / "current", True)
    for folder, model in ((old, "35b"), (new, "9b")):
        for test in ("ground-tp2", "detail-tp2", "agent-tp2"):
            reply = "click(500,500)" if test == "agent-tp2" and model == "35b" else "click 50 50"
            if test != "agent-tp2":
                reply = "click 500 500"
            sample = row(test=test.split("-")[0], point=[500, 500], hit=True, reply=reply)
            write_rows(folder / (test+".jsonl"), [sample])
        for tp in (1, 2):
            rows = [
                row(f"desktop-{i:03}", test="speed", warmup=i == 0, tokens=32,
                    prompt=100, payload_sha256=f"{model}-{i}", ttft_ms=10+tp+i,
                    tpot_ms=5+tp, e2e_ms=200+tp+i) for i in range(4)
            ]
            write_rows(folder / f"speed-tp{tp}.jsonl", rows)
    write_rows(new / "agent-matched-tp2.jsonl", [
        row(test="agent", reply="click(500,500)", point=[500, 500], hit=True)
    ])
    report = compare.analyze(old, new, upstream, current, ground_n=1, agent_n=1,
                             speed_n=4, warmups=1)
    assert report["ground"]["ground-tp2"]["9b"]["all"]["posthoc"]["hits"] == 1
    assert report["agents"]["9b_native_pixel"]["upstream"]["hits"] == 1
    assert report["agents"]["9b_matched_normalized"]["upstream"]["hits"] == 0
    assert report["agents"]["9b_matched_normalized"]["current"]["hits"] == 1
    assert report["speed"]["9b"]["tp2"]["n"] == 3
    assert "原版像素提示" in compare.markdown(report)
