"""Offline only: feed the frozen first response line into Pikadive's real action parser."""
import json
import re

from skydive_agent.actions.parser import parse_action_line
from summarize import RESULT, read


def replay():
    results = []
    for case in read("agent-tp2"):
        raw = case["reply"].strip().splitlines()[0]
        cmd = parse_action_line(raw)
        click = cmd is not None and cmd.verb == "click" and cmd.args.get("button", "left") == "left"
        function_style = bool(re.fullmatch(r"click\(\s*([0-9]{1,4})\s*,\s*([0-9]{1,4})\s*\)", raw, re.I))
        hit = False
        if click:
            x, y, w, h = case["bbox"]
            px = case["size"][0] * cmd.args["x"]/1000
            py = case["size"][1] * cmd.args["y"]/1000
            hit = x <= px <= x+w and y <= py <= y+h
        results.append(dict(id=case["id"], style="function" if function_style else "other",
                            parsed=click, hit=hit, old_parsed=click and not function_style,
                            old_hit=hit and not function_style))
    if len(set(r["id"] for r in results)) != 159:
        raise RuntimeError("Windows sample count differs")
    return results


if __name__ == "__main__":
    results = replay()
    (RESULT / "parser-replay.jsonl").write_text("".join(json.dumps(r)+"\n" for r in results), encoding="utf8")
    print({key:sum(r[key] for r in results) for key in ["old_parsed","old_hit","parsed","hit"]})
