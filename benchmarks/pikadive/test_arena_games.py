"""Offline checks for public Arena preparation and export validation."""
import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from arena_games import GAMES, MUSIC_GAMES, SPEECH_GAMES, setup, validate_export


@pytest.mark.parametrize("game", GAMES)
def test_setup_reads_prompt_without_starting_game(game):
    page = MagicMock()
    page.goto = AsyncMock()
    locator = MagicMock()
    locator.click = AsyncMock()
    locator.input_value = AsyncMock(return_value="Official agent prompt")
    page.locator.return_value = locator
    prompt, download = asyncio.run(setup(page, "http://localhost:1234", game))
    assert prompt == "Official agent prompt"
    assert download == ("#rDownload" if game == "cups" else "#download")
    selectors = [call.args[0] for call in page.locator.call_args_list]
    assert "#agentGuide" in selectors and "#prompt" in selectors
    assert all("start" not in selector.lower() for selector in selectors)
    assert any("official" in selector for selector in selectors)


def test_game_coverage():
    assert len(GAMES) == 13
    assert len({game.code for game in GAMES.values()}) == 13
    assert MUSIC_GAMES == {"chorus", "duet"}
    assert not MUSIC_GAMES & SPEECH_GAMES
    with pytest.raises(ValueError):
        asyncio.run(setup(MagicMock(), "http://localhost", "unknown"))


def ladder():
    return {
        "id": "that", "mode": "ladder", "role": "agent", "lang": "en",
        "seed": "live-01", "initialLevel": 1, "complete": True, "valid": 5, "average": 0, "passed": 0,
        "rounds": [{"level": i, "score": 0, "voided": False} for i in range(1, 6)],
    }


def test_zero_is_valid_and_bad_exports_are_rejected():
    assert validate_export("that", ladder())["score"] == 0
    for field, value in [
        ("id", "stop"), ("complete", False), ("valid", 4), ("role", "human"),
        ("lang", "zh"), ("seed", "practice"), ("initialLevel", 3), ("mode", "single"), ("average", 10),
    ]:
        report = ladder()
        report[field] = value
        with pytest.raises(ValueError):
            validate_export("that", report)
    report = ladder()
    report["rounds"][2]["voided"] = True
    with pytest.raises(ValueError):
        validate_export("that", report)
    report = ladder()
    report["rounds"][2]["score"] = float("nan")
    with pytest.raises(ValueError):
        validate_export("that", report)


@pytest.mark.parametrize("game", ["cups", "penguin"])
def test_existing_official_export(game):
    files = list((Path(__file__).parent / "results").glob(game + "-*.json"))
    if not files:
        pytest.skip("Official export not included")
    report = json.loads(files[0].read_text(encoding="utf8"))
    result = validate_export(game, report)
    assert result["score"] == (117 if game == "cups" else 108)
