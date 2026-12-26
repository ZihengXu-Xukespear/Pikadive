"""Exercise Windows transport and both upstream LLM paths, without a desktop."""

import asyncio
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import cast
from skydive_agent.api.skydive_session import SkydiveAppSession
from unittest.mock import AsyncMock

from bridge import RemoteWindows, SOURCE, config
from skydive_agent.types import ScreenFrame, ActionCommand
from skydive_agent.llm.client import UnifiedDualModeLLM


async def test_transport():
    assert SOURCE == Path(os.environ["UPSTREAM_ROOT"]).resolve()
    runtime = SimpleNamespace(cfg=config(), llm=None)
    runtime.cfg.agent.coord_space = "pixel"
    target = ScreenFrame(b"", 1280, 800)
    frame = ScreenFrame(b"", 640, 400)
    session = SimpleNamespace(
        runtime=runtime,
        base_runtime=runtime,
        mode="drive",
        latest_app_frame=target,
        display_id=1,
        _realtime=None,
        consume_asr_elapsed_ms=lambda: None,
        latest_app_seq=3,
        client_capabilities={"windows_executor"},
        next_cmd_id=lambda: "test",
        request_cmd=AsyncMock(return_value={"ok": True}),
        emit=AsyncMock(),
        set_label=AsyncMock(),
        _resolved_target=lambda: "windows",
    )
    remote = RemoteWindows(cast(SkydiveAppSession, session))

    async def send(verb, **kw):
        return await remote.execute(ActionCommand(verb, kw, verb), frame)

    assert not (await send("open_url", text="about:blank")).ok
    assert not (await send("open_app", text="test")).ok
    assert session.request_cmd.await_count == 0
    assert (await send("mouse_down", x=320, y=200)).ok
    item = session.request_cmd.await_args.args[1]
    assert json.loads(item["line"]) == {"verb": "mouse_down", "x": 640, "y": 400}
    assert (await send("stroke", points=[[1, 2], [400, 200]])).ok
    path = json.loads(session.request_cmd.await_args.args[1]["line"])["points"]
    assert path[0] == [2, 4] and path[-1] == [800, 400]
    assert (await send("click", x=320, y=200)).ok
    assert "640 400" in session.request_cmd.await_args.args[1]["line"]
    runtime.cfg.agent.coord_space = "normalized"
    assert (await send("click", x=500, y=740)).ok
    assert "640 591" in session.request_cmd.await_args.args[1]["line"]
    session.request_cmd.return_value = {"ok": False, "error": "no_frame_mapping"}
    assert not (await send("mouse_up", x=320, y=200)).ok
    denied = await send("click", x=320, y=200)
    assert not denied.ok and denied.error == "server_local_execution_disabled"
    session.latest_app_frame = None
    assert not (await send("circle", cx=240, cy=100, r=32)).ok
    print("Original code loaded, browser transport OK, desktop fallback disabled")


async def test_client():
    client = UnifiedDualModeLLM(config().llm)
    try:
        chunks = [
            c
            async for c in client.stream_fast_action(
                [{"role": "user", "content": "Respond with just the word ready."}]
            )
        ]
        assert "".join(chunks).strip()
        reply = await client.reflect_low_thinking(
            [
                {
                    "role": "user",
                    "content": 'Return exactly the JSON object {"task_completed":true,"should_continue":false,"next_action_plan":""}.',
                }
            ]
        )
        assert isinstance(json.loads(reply.content), dict)
        print("Fast action and slow JSON response OK")
    finally:
        await client.aclose()


if __name__ == "__main__":
    asyncio.run(test_transport())
    if "--online" in sys.argv:
        asyncio.run(test_client())
