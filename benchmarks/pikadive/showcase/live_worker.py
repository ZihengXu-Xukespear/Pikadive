"""Optional private Pikadive single-frame inference worker on the compute node.

Use under node.sh's environment with a private Unix socket. Serves only the
configured model and local ASR. No network URL or executable input from clients.
"""

from __future__ import annotations

import base64
import json
import os
import time
import uuid
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from skydive_agent.audio.asr import LocalSenseVoiceASR
from skydive_agent.config import load_config
from skydive_agent.llm.client import UnifiedDualModeLLM

root = Path.home() / "skydive"
config = load_config(root / "MiniSkydive/config.toml")
config.llm.base_url = "http://127.0.0.1:18182/v1"
config.llm.model = "Qwen3.6-35B-A3B"
config.llm.api_key_value = os.environ["VLLM_API_KEY"]
config.llm.fallback_base_url = ""
config.llm.action_max_tokens = 160
config.llm.dialect = "qwen3"
config.asr.mode = "local"
config.asr.local_model_dir = str(root / "models/sensevoice")
recognizer = LocalSenseVoiceASR(config.asr, auto_download=False)


async def handler(ws: WebSocket):
    await ws.accept()
    sid = "s_" + uuid.uuid4().hex[:16]
    client = UnifiedDualModeLLM(config.llm, session_id=sid)
    await ws.send_json({"session": sid, "model": config.llm.model})
    try:
        while True:
            data = await ws.receive_json()
            started = time.monotonic()
            if data.get("kind") == "speech":
                samples = base64.b64decode(data["pcm"], validate=True)
                event = await recognizer.transcribe(samples, 16000)
                await ws.send_json({"text": event.text})
                continue
            content = []
            for encoded in data.get("images", []):
                if not (encoded.startswith("/9j/") and len(encoded) < 900000):
                    raise ValueError("Bad JPEG")
                content.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": "data:image/jpeg;base64," + encoded},
                    }
                )
            content.append({"type": "text", "text": data["state"][:6500]})
            messages = [
                {"role": "system", "content": data["prompt"][:6000]},
                {"role": "user", "content": content},
            ]
            answer = "".join(
                [s async for s in client.stream_fast_action(messages)]
            ).strip()
            latency = round(1000 * (time.monotonic() - started))
            await ws.send_json(
                {"text": answer, "ms": latency, "usage": client.last_usage}
            )
            print(
                json.dumps(
                    {
                        "session": sid,
                        "serial": data.get("serial"),
                        "ms": latency,
                        "n": len(answer),
                    }
                ),
                flush=True,
            )
    except WebSocketDisconnect:
        pass
    finally:
        await client.aclose()


if __name__ == "__main__":
    os.umask(0o077)
    sock = Path("pikadive-capture.sock")
    sock.unlink(missing_ok=True)
    app = Starlette(routes=[WebSocketRoute("/fast", handler)])
    uvicorn.run(app, uds=str(sock), access_log=False, log_level="warning")
