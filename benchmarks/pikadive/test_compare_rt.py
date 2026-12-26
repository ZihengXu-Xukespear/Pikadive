"""Guard the reporting denominator and its source data."""
import json

import pytest

import compare_rt as rt


def test_zero_and_incomplete_use_different_denominators(tmp_path, monkeypatch):
    monkeypatch.setattr(rt, "HERE", tmp_path)
    monkeypatch.setattr(rt, "OUT", tmp_path)
    out = tmp_path / "release"
    out.mkdir()
    log = out / "robot.log"
    log.write_text("Transition guard ready: True\nAudio: 24000 samples, 1/2 nonzero packets\n"
                   "Frames: 80. Duration: 10.00s\n", encoding="utf8")
    ladder = {"mode": "ladder", "seed": "live-01", "initialLevel": 1, "id": "robot",
              "lang": "en", "role": "agent", "complete": True, "valid": 5, "average": 0,
              "rounds": [{"level": i, "score": 0} for i in range(1, 6)]}
    export = out / "robot-1.json"
    assert rt.score("release", "robot", {}) is None
    export.write_text(json.dumps(ladder), encoding="utf8")
    assert rt.score("release", "robot", {})["score"] == 0
    export.write_text(json.dumps(dict(ladder, complete=False)), encoding="utf8")
    assert "invalid" in rt.score("release", "robot", {})
    (out / "robot-2.json").write_text(json.dumps(ladder), encoding="utf8")
    with pytest.raises(ValueError, match="Multiple exports"):
        rt.score("release", "robot", {})


def test_empty_decision_stream_has_no_invented_latency():
    timing = rt.timing([])
    assert timing["decisions"] == 0
    assert timing["ttft_ms"] is None
    assert timing["median_gap_s"] is None


def scored(value, **metadata):
    return dict(score=value, version="0.5", edition="classic", seed="live-01", **metadata)


def row(code, before=None, initial=None, after=None):
    return dict(id=code.lower(), code=code, before=before, initial=initial, after=after,
                mini=100, skydive=200)


def test_means_expose_each_denominator_and_keep_legacy_keys():
    rows = [
        row("A1", scored(0), scored(20), scored(40)),
        row("A2", scored(100), {"invalid": "incomplete"}, scored(200)),
        row("B1", None, scored(80), scored(120)),
        row("B2", scored(30), scored(50), None),
    ]
    result = rt.summarize_sets(rows)
    assert result["before_tasks"] == ["A1", "A2", "B2"]
    assert result["initial_tasks"] == ["A1", "B1", "B2"]
    assert result["valid_tasks"] == ["A1", "A2", "B1"]
    assert result["matched_tasks"] == ["A1", "A2"]
    assert result["triple_tasks"] == ["A1"]
    assert result["matched_means"] == dict(before=50, after=120, mini=100, skydive=200)
    assert result["triple_means"] == dict(before=0, initial=20, after=40, mini=100, skydive=200)
    assert result["valid"] == 3 and result["paired"] == 2 and result["triple_valid"] == 1


@pytest.mark.parametrize("field,value", [("version", "0.6"), ("edition", "advanced"), ("seed", "other")])
def test_comparison_rejects_different_official_metadata(field, value):
    changed = scored(10)
    changed[field] = value
    with pytest.raises(ValueError, match=f"inconsistent {field}"):
        rt.summarize_sets([row("A1", scored(0), None, changed)])


def test_missing_metadata_is_not_a_verified_match():
    changed = scored(10)
    changed.pop("seed")
    with pytest.raises(ValueError, match="missing seed"):
        rt.summarize_sets([row("A1", scored(0), None, changed)])


def test_incomplete_runs_do_not_enter_any_means():
    result = rt.summarize_sets([row("A1", {"invalid": "incomplete"}, None, None)])
    assert result["triple_tasks"] == result["matched_tasks"] == result["valid_tasks"] == []
    assert result["triple_means"] == result["matched_means"] == result["valid_means"] == {}


def test_cups_response_time_uses_all_answers_and_exposes_hit_only_number(tmp_path, monkeypatch):
    # Only timing and scoring fields from the original run are needed.
    dest = tmp_path / "results"
    dest.mkdir()
    data = rt.HERE / "fixtures" / "cups-response.json"
    (dest / "cups-1.json").write_bytes(data.read_bytes())
    (dest / "cups-session.txt").write_text("Frames: 737. Duration: 223.41s\n", encoding="utf8")
    monkeypatch.setattr(rt, "HERE", tmp_path)
    row = rt.score("before", "cups", {})
    assert row["hits"] == 2
    assert row["answered"] == 4 and row["timeouts"] == 6
    assert row["median_response_ms"] == 6638.5
    assert row["official_hit_ms"] == 6542.5
