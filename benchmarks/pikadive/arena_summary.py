"""Extract only completed, valid official Arena exports. Keep every round."""
from pathlib import Path
import json
import math

RESULT = Path(__file__).parent / "results"


def extract(game):
    files = list(RESULT.glob(game + "-*.json"))
    if len(files) != 1:
        raise ValueError(f"Expected exactly one exported run for {game}")
    v = json.loads(files[0].read_text(encoding="utf8"))
    rounds = v["rounds"]
    assert v["mode"] == "ladder"
    if game == "cups":
        assert v["player"]["type"] == "agent" and v["seedBase"] == "A1-official-v1"
        assert v["env"]["viewport"] == [1280, 800] and len(rounds) == 10
        assert not v["summary"]["flags"] and sum(r["points"] for r in rounds) == v["score"]
        return {"score":v["score"], "rounds":10, "hits":sum(r["correct"] for r in rounds),
                "timeouts":sum(r["outcome"] == "timeout" for r in rounds),
                "points":[r["points"] for r in rounds], "version":v["version"], "source":files[0].name}
    assert v["role"] == "agent" and v["lang"] == "en" and v["complete"]
    assert len(rounds) == v["valid"] == 5 and not any(r["voided"] for r in rounds)
    assert [r["level"] for r in rounds] == [1, 2, 3, 4, 5]
    points = [r["score"] for r in rounds]
    assert v["average"] == math.floor(sum(points)/5 + .5)
    return {"score":v["average"], "rounds":5, "passed":v["passed"], "points":points,
            "version":v["version"], "edition":v["edition"], "seed":v["seed"], "source":files[0].name}


if __name__ == "__main__":
    summary = {game:extract(game) for game in ("cups", "penguin")}
    print(summary)
    (RESULT / "arena-summary.json").write_text(json.dumps(summary, indent=2)+"\n",encoding="utf8")
