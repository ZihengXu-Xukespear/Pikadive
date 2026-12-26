"""Evaluate the frozen ScreenSpot cases with the original or matched action prompt."""

import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import measure  # noqa: E402


def bind_upstream():
    root = Path(os.environ["UPSTREAM_ROOT"]).resolve()
    sys.path.insert(0, str(root / "src"))
    from skydive_agent.agent import prompts

    if Path(prompts.__file__).resolve().parents[3] != root:
        raise RuntimeError("Unexpected agent module")
    return prompts.build_system_prompt("windows")


def check_run(args, original):
    files = [
        HERE / "static_eval.py",
        HERE / "node9.sh",
        Path(measure.__file__),
        HERE / "manifest.json",
        HERE / "matched_prompt.txt",
        Path("desktop.json"),
        Path("web.json"),
        Path("mobile.json"),
    ]
    meta = dict(
        model=args.model,
        tp=args.tp,
        label=args.label,
        limit=args.limit,
        upstream="dcd095abbcc23d3f35b64e15087e6e940232bda9",
        prompt_sha256=hashlib.sha256(original.encode()).hexdigest(),
        files={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
    )
    stem = ("pilot-" if args.limit else "") + f"{args.label}-tp{args.tp}"
    target = Path(stem + ".jsonl")
    path = Path(stem + ".meta.json")
    if path.exists() and json.loads(path.read_text()) != meta:
        raise RuntimeError(
            f"Run settings changed for {stem}. Use a new output directory."
        )
    if target.exists() and args.resume:
        if not path.exists():
            raise RuntimeError("Existing result has no run metadata")
        rows = [json.loads(line) for line in target.read_text().splitlines()]
        if any(r["tp"] != args.tp or r["test"] != args.test for r in rows):
            raise RuntimeError("Incompatible previous result")
        if any("error" in r for r in rows):
            # Keep the original attempt. Only successful samples are reused.
            import time

            target.rename(target.with_suffix(f".failed-{time.time_ns()}.jsonl.bak"))
            target.write_text(
                "".join(json.dumps(r) + "\n" for r in rows if "error" not in r)
            )
    path.write_text(json.dumps(meta, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "label", choices=["speed", "ground", "detail", "agent", "agent-matched"]
    )
    parser.add_argument("--tp", type=int, choices=[1, 2], required=True)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    args.test = args.label.split("-")[0]
    args.upstream_pixels = args.label == "agent"
    args.host = "http://127.0.0.1:18183/v1"
    args.model = "Qwen3.5-9B"
    original = bind_upstream()
    if args.upstream_pixels:
        args.agent_prompt = original
    if args.label == "agent-matched":
        args.agent_prompt = (HERE / "matched_prompt.txt").read_text(encoding="utf8")
    check_run(args, original)
    asyncio.run(measure.run(args))
