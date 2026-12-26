"""Extract action timings only for explicitly-listed benchmark sessions.

Run from the private SCUT cache containing runs/, with a JSON map of names to
session IDs. Do not send a whole runs directory or user prompt logs to a report.
"""
import argparse
import json
from pathlib import Path
import re


def extract(ids):
    result = {}
    for key, name in ids.items():
        if not re.fullmatch(r"s_[0-9a-f]{16}", name):
            raise ValueError("Invalid session ID")
        path = Path("runs") / name / "events.jsonl"
        if not path.is_file():
            raise FileNotFoundError(name)
        rows = [json.loads(s) for s in path.read_text(encoding="utf8").splitlines()]
        result[key] = [
            {"t": round(x["ts"] - rows[0]["ts"], 3),
             "step": x["step"], "kind": x["kind"],
             "ms": x.get("elapsed_ms", x.get("ttft_ms")),
             "verbs": [a.get("verb") for a in x.get("results", [])],
             "exec_ms": [a.get("elapsed_ms") for a in x.get("results", [])]}
            for x in rows if x["kind"] in ("fast_action", "reflection")
        ]
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mapping", type=Path, help="JSON object mapping run/game to public benchmark session IDs")
    print(json.dumps(extract(json.loads(p.parse_args().mapping.read_bytes())), indent=2))
