import csv
import json

import pytest
from arena_games import GAMES
from compare_arena9 import build, render, write


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf8")


def ladder(game, points, edition="classic"):
    return {"id": game, "mode": "ladder", "role": "agent", "lang": "en",
            "seed": "live-01", "initialLevel": 1, "complete": True, "valid": 5,
            "average": int(sum(points) / 5 + .5), "version": "0.5", "edition": edition,
            "rounds": [{"level": i, "score": p, "voided": False}
                       for i, p in enumerate(points, 1)]}


@pytest.fixture
def root(tmp_path):
    rows: list[dict] = [{"id": name, "code": game.code, "title": game.title, "mini": 100, "skydive": 200}
            for name, game in GAMES.items()]
    put(tmp_path / "round2" / "summary.json", {"rows": rows})
    put(tmp_path / "round2" / "release" / "stop-1.json", ladder("stop", [0] * 5))
    next(r for r in rows if r["id"] == "stop")["after"] = {
        "artifact": "round2/release/stop-1.json", "score": 0}
    put(tmp_path / "round2" / "summary.json", {"rows": rows})
    put(tmp_path / "round3" / "supplement" / "stop-1.json", ladder("stop", [900] * 5))
    put(tmp_path / "round3" / "upstream9" / "stop-1.json", ladder("stop", [100] * 5))
    return tmp_path


def test_fixed_strategy_and_matched_mean(root, tmp_path):
    data = build(root)
    assert len(data["rows"]) == 13
    assert data["common"]["tasks"] == ["C1"]
    assert data["common"]["means"] == {"after": 0, "upstream9": 100, "mini": 100, "skydive": 200}
    assert data["individual_means"]["supplement"]["supplement"] == 900
    assert data["guard_common"]["means"] == {"supplement": 900, "upstream9": 100, "mini": 100, "skydive": 200}
    assert data["coverage"]["upstream9"] == ["C1"]
    assert [r["code"] for r in data["rows"] if r["excluded"]] == ["B2", "E1"]
    out = tmp_path / "out"
    write(data, out)
    assert json.loads((out / "ARENA.json").read_text(encoding="utf8"))["common"] == data["common"]
    with (out / "ARENA.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    assert len(rows) == 14
    assert "0" in next(row for row in rows if row[0] == "C1")
    assert "暂无" in render(data)[0]


def test_invalid_and_mismatched_are_not_zero_or_matched(root):
    p = root / "round3" / "upstream9" / "stop-1.json"
    report = ladder("stop", [100] * 5, edition="advanced")
    put(p, report)
    data = build(root)
    assert data["common"]["tasks"] == []
    assert data["noncomparable"] == ["C1"]
    report["complete"] = False
    put(p, report)
    data = build(root)
    row = next(r for r in data["rows"] if r["id"] == "stop")
    assert row["runs"]["upstream9"]["status"] == "invalid"
    assert data["coverage"]["upstream9"] == []
    assert data["individual_means"]["upstream9"] == {}


def test_duplicate_exports_rejected(root):
    put(root / "round3" / "upstream9" / "stop-2.json", ladder("stop", [200] * 5))
    with pytest.raises(ValueError, match="Multiple exports"):
        build(root)


def test_retry_only_replaces_invalid_attempt_never_a_valid_zero(root):
    first = root / "round3/upstream9/stop-1.json"
    put(first, {**ladder("stop", [800] * 5), "complete": False})
    put(root / "round3/retry9/stop-2.json", ladder("stop", [0] * 5))
    record = next(r for r in build(root)["rows"] if r["id"] == "stop")["runs"]["upstream9"]
    assert record["score"] == 0 and record["source"] == "round3/retry9/stop-2.json"
    assert record["prior_attempt"]["status"] == "invalid"
    put(first, ladder("stop", [0] * 5))
    put(root / "round3/retry9/stop-2.json", ladder("stop", [900] * 5))
    record = next(r for r in build(root)["rows"] if r["id"] == "stop")["runs"]["upstream9"]
    assert record["score"] == 0 and record["source"] == "round3/upstream9/stop-1.json"
