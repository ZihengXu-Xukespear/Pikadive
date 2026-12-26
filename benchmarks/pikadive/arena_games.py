"""Prepare the public Arena UI and validate its downloaded ladder reports.

This module never starts a game. The caller owns observation, audio capture,
input dispatch and the final export. Game content and scoring remain in Arena.
"""

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Game:
    code: str
    title: str
    speech: bool = False
    music: bool = False


GAMES = {
    "cups": Game("A1", "Where’s the Ball?"),
    "penguin": Game("A2", "Draw a Way Home"),
    "that": Game("B1", "That One!", speech=True),
    "chorus": Game("B2", "Catch the Chorus", music=True),
    "foley": Game("B3", "Foley Studio"),
    "stop": Game("C1", "Not You!", speech=True),
    "studio": Game("C2", "Poster Partners", speech=True),
    "courier": Game("D1", "Memory Express", speech=True),
    "festival": Game("D2", "Festival Manager", speech=True),
    "duet": Game("E1", "Play a Duet", music=True),
    "desk": Game("E2", "Deadline Desk", speech=True),
    "mask": Game("E3", "Live Privacy Guard", speech=True),
    "robot": Game("E4", "Conveyor Robot", speech=True),
}
SPEECH_GAMES = frozenset(name for name, game in GAMES.items() if game.speech)
MUSIC_GAMES = frozenset(name for name, game in GAMES.items() if game.music)


async def setup(page, base: str, game: str) -> tuple[str, str]:
    """Read the standard agent prompt from the visible preparation UI."""
    if game not in GAMES:
        raise ValueError(f"Unknown Arena game: {game}")
    if game == "cups":
        await page.goto(base + "/cups.html?lang=en&role=agent")
        await page.locator("#entrySum").click()
        for selector in (
            "#segPlayer [data-v=agent]", "#modes [data-v=ladder]",
            "#segSeed [data-v=official]", "#btnCloseSettings",
        ):
            await page.locator(selector).click()
        close, download = "#guideClose", "#rDownload"
    else:
        await page.goto(base + "/index.html?lang=en#" + game)
        await page.locator("#choose").click()
        for selector in (
            "#role [data-value=agent]", "#mode [data-value=ladder]",
            "#level [data-value='1']", "#seedMode [data-value=official]", "#save",
        ):
            await page.locator(selector).click()
        close, download = "#close", "#download"
    await page.locator("#agentGuide").click()
    prompt = await page.locator("#prompt").input_value()
    await page.locator(close).click()
    if not prompt.strip():
        raise RuntimeError(f"Empty official prompt for {game}")
    return prompt, download


def validate_export(game: str, report: dict) -> dict:
    """Validate a completed official English ladder export and return a summary.

    Cups has its own page and export schema. Other games share the Arena
    ladder envelope. A zero score is valid when the run itself is valid.
    """
    if game not in GAMES or not isinstance(report, dict):
        raise ValueError("Unknown game or invalid report")
    rounds = report.get("rounds")
    if (report.get("mode") != "ladder" or not isinstance(rounds, list)
            or not all(isinstance(r, dict) for r in rounds)):
        raise ValueError("Expected an official ladder export")
    if game == "cups":
        player = report.get("player")
        summary = report.get("summary")
        env = report.get("env")
        if (not isinstance(player, dict) or not isinstance(summary, dict) or not isinstance(env, dict)
                or player.get("type") != "agent"
                or report.get("seedBase") != "A1-official-v1" or len(rounds) != 10
                or summary.get("flags") or env.get("viewport") != [1280, 800]):
            raise ValueError("Invalid Cups ladder")
        points = [r["points"] for r in rounds]
        if sum(points) != report["score"]:
            raise ValueError("Cups score does not match rounds")
        return {
            "score": report["score"], "rounds": len(rounds), "points": points,
            "hits": sum(bool(r["correct"]) for r in rounds),
            "timeouts": sum(r["outcome"] == "timeout" for r in rounds),
            "version": report.get("version"),
        }
    if (report.get("id") != game or report.get("role") != "agent"
            or report.get("lang") != "en" or report.get("complete") is not True
            or report.get("seed") != "live-01" or report.get("initialLevel") != 1
            or report.get("valid") != 5 or len(rounds) != 5
            or any(r.get("voided") for r in rounds)
            or [r.get("level") for r in rounds] != [1, 2, 3, 4, 5]):
        raise ValueError(f"Invalid {game} ladder")
    points = [r.get("score") for r in rounds]
    if (not all(type(p) in (int, float) and math.isfinite(p) and 0 <= p <= 1000 for p in points)
            or report.get("average") != math.floor(sum(points) / len(points) + .5)):
        raise ValueError(f"Invalid {game} score")
    return {
        "score": report["average"], "rounds": len(rounds), "points": points,
        "passed": report.get("passed"), "version": report.get("version"),
        "edition": report.get("edition"), "seed": report.get("seed"),
    }
