"""Render an offline, self-contained Pikadive evaluation dashboard."""
import base64
import json
from pathlib import Path

from summarize import RESULT, read

HERE = Path(__file__).resolve().parent


def build():
    summary = json.loads((RESULT / "summary.json").read_text(encoding="utf8"))
    raw = json.loads((RESULT / "asr-results.summary.json").read_text(encoding="utf8"))
    parsed = read("parser-replay")
    scores = summary["grounding"]
    data = {
        "groups": scores,
        "sensitivity": summary["sensitivity"],
        "strict": summary["strict"]["ground"]["all"],
        "speed": summary["speed"],
        "voice": raw["by_language"],
        "parser": [sum(row[key] for row in parsed) for key in ("old_hit", "hit")],
        "arena": json.loads((RESULT / "arena-summary.json").read_text(encoding="utf8")),
    }
    logo = (HERE.parents[1] / "src/skydive_agent/api/volt.png").read_bytes()
    html = (HERE / "dashboard.template.html").read_text(encoding="utf8")
    (HERE / "Pikadive.html").write_text(
        html.replace("__DATA__", json.dumps(data, ensure_ascii=False))
            .replace("__MASCOT__", base64.b64encode(logo).decode()),
        encoding="utf8")


if __name__ == "__main__":
    build()
