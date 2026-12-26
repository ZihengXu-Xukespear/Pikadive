"""Run independent, serial official ladders on the configured desktop backend."""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import subprocess
import sys

from arena_games import GAMES, MUSIC_GAMES

HERE = Path(__file__).resolve().parent
SUPPORTED = [name for name in GAMES if name not in MUSIC_GAMES]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--guard", action="store_true")
    parser.add_argument("--realtime", action="store_true")
    parser.add_argument("--games", nargs="+", choices=SUPPORTED, default=SUPPORTED)
    parser.add_argument("--url", default="ws://127.0.0.1:18790/v1/session")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    failed = []
    for game in args.games:
        path = args.output / (game + ".log")
        if path.exists() or any(args.output.glob(game + "-*.json")):
            raise FileExistsError(f"Existing evidence for {game}. Choose a new run directory.")
        command = [sys.executable, "-u", str(HERE / "arena_run.py"), "--game", game,
                   "--interval", "0.085" if args.realtime else "0.25",
                   "--url", args.url, "--timeout", "685", "--output", str(args.output)]
        if args.guard:
            command.append("--guard")
        if args.realtime:
            command.append("--realtime")
        print(datetime.now().isoformat(timespec="seconds"), "start", game, flush=True)
        with path.open("x", encoding="utf8") as log:
            result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=False)
        if result.returncode:
            failed.append(game)
        print(datetime.now().isoformat(timespec="seconds"), "exit", game, result.returncode, flush=True)
    if failed:
        print("Missing or invalid scores:", ", ".join(failed))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
