import asyncio
import json
from types import SimpleNamespace

import pytest

from skydive_agent.api.skydive_session import _SkydiveWireExecutor, _windows_extended_wire_line
from skydive_agent.actions.parser import parse_action_line
from skydive_agent.agent.prompts import build_system_prompt
from skydive_agent.api.skydive_session import translate_command_to_skydive
from skydive_agent.types import ActionCommand, ScreenFrame


def frame(w, h):
    return ScreenFrame(jpeg_bytes=b"", width=w, height=h)


def command(verb, **args):
    return ActionCommand(verb=verb, args=args, raw="untrusted raw")


def test_normalized_prompt_and_desktop_mapping():
    prompt = build_system_prompt("windows", coord_space="normalized")
    assert "500 500" in prompt and "0..1000" in prompt
    assert "exact screenshot pixel" not in prompt and "0..W, 0..H" not in prompt
    assert "exact screenshot pixel" in build_system_prompt("windows")
    line, _ = translate_command_to_skydive(
        command("click", x=500, y=500), frame(1280, 800), display_id=1, coord_space="normalized",
    )
    assert line == "click 640 400"


def test_extended_wire_coordinates_and_text():
    model, client = frame(500, 250), frame(1000, 500)
    cmd = command("ellipse", cx=100, cy=50, rx=20, ry=10, angle=45)
    result = json.loads(_windows_extended_wire_line(cmd, model, client, "pixel"))
    assert result == dict(verb="ellipse", cx=200, cy=100, rx=40, ry=20, angle=45, segments=36)
    result = json.loads(_windows_extended_wire_line(
        command("stroke", points=[[0, 0], [500, 250]]), model, client, "pixel"
    ))
    assert result["points"] == [[0, 0], [999, 499]]
    result = json.loads(_windows_extended_wire_line(
        command("open_app", text='记事本 "test"'), None, None, "pixel"
    ))
    assert result == {"verb": "open_app", "text": '记事本 "test"'}
    parsed = parse_action_line(json.dumps(result))
    assert parsed.verb == "open_app" and parsed.args["text"] == result["text"]
    with pytest.raises(ValueError):
        _windows_extended_wire_line(command("mouse_down", x=float("nan"), y=1), model, client, "pixel")


def test_remote_extended_actions_never_execute_on_brain():
    class Session:
        mode = "live"
        client_capabilities = {"windows_executor"}
        latest_app_seq = 1
        latest_app_frame = frame(1000, 500)
        runtime = SimpleNamespace(cfg=SimpleNamespace(agent=SimpleNamespace(coord_space="pixel", dry_run=False)))
        base_runtime = runtime
        sent = []

        def _resolved_target(self):
            return "windows"

        def next_cmd_id(self):
            return "test"

        async def request_cmd(self, cmd_id, item, **kwargs):
            self.sent.append(item)
            return {"ok": True}

    async def run():
        session = Session()
        executor = _SkydiveWireExecutor(session)
        cmd = command("open_url", text="https://example.com")
        assert (await executor.execute(cmd, None)).ok
        assert json.loads(session.sent[0]["line"])["text"] == "https://example.com"
        session.mode = "dry-run"
        assert (await executor.execute(cmd, None)).simulated
        assert len(session.sent) == 1

    asyncio.run(run())
