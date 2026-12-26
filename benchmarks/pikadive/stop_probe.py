"""Measure only Esc request/ack round trip on a separate, inactive dry-run connection."""
import argparse
import asyncio
import json
from pathlib import Path
import statistics
import time
import websockets


async def probe(output: Path | None = None, port: int = 18790, label: bool = False):
    url = f"ws://127.0.0.1:{port}/v1/session"
    rows = []
    async with websockets.connect(url) as ws:
        async def send(kind, data):
            await ws.send(json.dumps({"type":kind,"data":data}))

        await send("session.create", {"client":"Pikadive-Stop-Probe", "mode":"dry-run",
                                     "modes":["dry-run"], "live":False})
        async with asyncio.timeout(10):
            while json.loads(await ws.recv())["type"] != "session.created":
                pass
        async def wait_label(expected):
            async with asyncio.timeout(5):
                while True:
                    message = json.loads(await ws.recv())
                    if (message["type"] == "computer.label.updated"
                            and message["data"].get("label") == expected):
                        return

        # Both upstream and Pikadive deduplicate status labels. Reset to Idle
        # between measurements, outside the timed interval.
        for seq in range(32):
            await asyncio.sleep(.15)
            start = time.perf_counter()
            if label:
                await send("computer.input.nack", {"scope": "escape"})
                await wait_label("Paused")
                elapsed = (time.perf_counter() - start) * 1000
                rows.append(dict(id=seq, event="Paused", warmup=seq < 2, rtt_ms=round(elapsed, 3)))
                await send("computer.input.nack", {"scope": "user"})
                await wait_label("Idle")
                continue
            await send("computer.input.nack", {"scope":"escape","stop_id":seq})
            async with asyncio.timeout(5):
                while True:
                    msg = json.loads(await ws.recv())
                    if msg["type"] != "computer.input.cancelled":
                        continue
                    elapsed = (time.perf_counter()-start)*1000
                    ack = msg["data"]["stop_id"]
                    rows.append({"id":seq,"ack":ack,"warmup":seq<2,"rtt_ms":round(elapsed,3)})
                    if ack != seq:
                        raise RuntimeError("Unexpected stop acknowledgement")
                    break
    out = output or Path(__file__).parent / "results" / "stop.jsonl"
    out.parent.mkdir(exist_ok=True)
    out.write_text("".join(json.dumps(r)+"\n" for r in rows), encoding="utf8")
    ms = sorted(float(x["rtt_ms"]) for x in rows[2:])
    print("Control RTT in ms",len(ms),statistics.median(ms),ms[-2],max(ms))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--port", type=int, default=18790)
    parser.add_argument("--label", action="store_true", help="Measure shared Paused event instead of numbered acknowledgement")
    args = parser.parse_args()
    asyncio.run(probe(args.output, args.port, args.label))
