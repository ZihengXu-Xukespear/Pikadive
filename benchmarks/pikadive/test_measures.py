"""Offline score/integrity checks. No audio, model, or real desktop actions."""
import json

import pytest

import summarize as metrics


@pytest.mark.parametrize("response", [
    "click 0 1000", "(0, 1000)", "0,1000", "[0, 1000]", "0 1000",
    '<points x1="0" y1="1000" alt="item">',
])
def test_normalized_point(response):
    assert metrics.normalize_reply(response)[0] == [0, 1000]


@pytest.mark.parametrize("response", [
    "1200 1", "-3,45", "3,7,8,111", "click 900 34\nclick 10 20",
    '<points x1="110" y1="83" x2="500" y2="61">', "a point 300,345", "noop",
])
def test_ambiguous_and_invalid_response(response):
    assert metrics.normalize_reply(response)[0] is None


def test_score_checks_edges_and_failing_predictions():
    trials = [{"point":[250,500],"size":[800,600],"bbox":[180,280,20,20],"hit":True},
              {"point":None,"size":[800,600],"bbox":[0,0,1,1],"hit":False}]
    stats = metrics.score(trials)
    assert stats["hits"] == 1 and stats["n"] == 2 and stats["pct"] == 50
    assert stats["bad_output"] == 1
    assert stats["wilson95"][0] < 50 < stats["wilson95"][1]


def test_pairing_when_measurements_present():
    if not (metrics.RESULT / "speed-tp2.jsonl").exists():
        pytest.skip("Hardware timing logs not present")
    assert metrics.speed()["tp1"]["n"] == 24


def test_control_channel():
    if not (metrics.RESULT / "stop.jsonl").exists():
        pytest.skip("Esc probe not yet run")
    data = [row for row in metrics.read("stop") if not row["warmup"]]
    assert len(data) == 30 and all(row["id"] == row["ack"] for row in data)


def test_audio_totals():
    path = metrics.RESULT / "asr-results.summary.json"
    if not path.exists():
        pytest.skip("Speech evaluation not present")
    data = json.loads(path.read_text(encoding="utf8"))["by_language"]
    for lang, stats in data.items():
        rows = [r for r in metrics.read("asr-results") if r["language"] == lang]
        assert len(rows) == stats["samples"]
        assert sum(r["edit_distance"] for r in rows) == stats["edit_distance"]


def test_sensitivity_keeps_invalid_answers_in_denominator():
    rows = [
        dict(format="pair", reply="40 40", hit=True),
        dict(format="xml", reply='<points x1="5" y1="4">A</points> ', hit=True),
        dict(format="xml", reply='<points x1="1" y1="2">B', hit=True),
        dict(format="rejected", reply="no result", hit=False),
    ]
    assert metrics.sensitivity(rows) == {
        "n": 4, "unclosed_xml": 1, "hits_excluding_unclosed": 2, "pct_excluding_unclosed": 50.0,
    }


def test_official_exports():
    import arena_summary
    if not (metrics.RESULT / "arena-summary.json").exists():
        pytest.skip("Arena exports not present")
    expected = json.loads((metrics.RESULT / "arena-summary.json").read_bytes())
    assert expected == {g: arena_summary.extract(g) for g in ("cups", "penguin")}
