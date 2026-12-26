"""Ask the same live 35B fast head to select a visible light by index."""

import asyncio
import json

import websockets
from live_lights import circles


class LightPanel:
    def __init__(self, port, log):
        self.port = port
        self.log = log
        self.busy = False
        self.active = False
        self.n = 0
        self.last = 0
        self.ws = None

    async def close(self):
        if self.ws:
            await self.ws.close()

    async def inspect(self, jpeg):
        measured = await asyncio.to_thread(circles, jpeg)
        if len(measured) >= 5:
            self.log("shapes", measured=measured)
        samples = sorted((x, y, c) for x, y, r, c in measured if 12 <= r <= 25)
        bulbs = sorted((x, y, c) for x, y, r, c in measured if 31 <= r <= 53)
        self.active = len(samples) == len(bulbs) and len(bulbs) >= 3
        if not self.active:
            return None
        self.n += 1
        if self.ws is None:
            self.ws = await websockets.connect(f"ws://127.0.0.1:{self.port}/fast")
            first = json.loads(await self.ws.recv())
            if first["model"] != "Qwen3.6-35B-A3B":
                raise RuntimeError("Unexpected model")
            self.log("panel-session", **first)
        status = (
            "Compare these ordered rows. Target colors, left to right: "
            + str([pt[2] for pt in samples])
            + ". Current row from left: "
            + str([pt[2] for pt in bulbs])
            + ". Select the index (counting from 1) of ONE lamp to cycle if different from the target in that position. Return 0 if identical. Return a single digit only."
        )
        await self.ws.send(
            json.dumps(
                {
                    "serial": self.n,
                    "prompt": "You control a light panel. Return only a digit from 0 through 6, no words.",
                    "state": status,
                }
            )
        )
        resp = json.loads(await self.ws.recv())
        raw = resp["text"].strip()
        self.log(
            "panel-decision",
            serial=self.n,
            observation=status,
            answer=raw,
            remote_ms=resp["ms"],
            centers=bulbs,
        )
        n = int(raw) if raw.isdigit() else 0
        if 1 <= n <= len(bulbs):
            x, y, _color = bulbs[n - 1]
            return f"click {x} {y}"
        return None
