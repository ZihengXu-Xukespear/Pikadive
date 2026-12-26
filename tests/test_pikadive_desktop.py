import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from PIL import Image

from skydive_agent.api.skydive_session import SkydiveAppSession
from windows.miniskydive_win import MiniSkydiveWindowsClient
from windows import ui_theme


def test_stop_ack_follows_old_task_completion():
    events = []

    async def stop(*args, **kwargs):
        events.append("stopped")

    async def emit(kind, **data):
        events.append((kind, data))

    channel = SkydiveAppSession.__new__(SkydiveAppSession)
    channel.live_on = False
    channel._realtime = None
    channel._discard_pending_speech = Mock()
    channel.runtime = SimpleNamespace(stop_current=stop)
    channel._close_active_tasks = AsyncMock()
    channel.set_label = AsyncMock()
    channel.emit = emit
    asyncio.run(channel.handle_json(json.dumps({
        "type": "computer.input.nack", "data": {"scope": "escape", "stop_id": 4},
    })))
    assert events == ["stopped", ("computer.input.cancelled", {"stop_id": 4})]
    channel._close_active_tasks.assert_awaited_once()


def test_esc_needs_matching_ack_before_next_action(monkeypatch):
    monkeypatch.setenv("SKYDIVE_MANAGED_SERVER", "1")
    ui = MiniSkydiveWindowsClient.__new__(MiniSkydiveWindowsClient)
    ui._post_net = Mock(return_value=True)
    ui.clear_ink = Mock()
    ui._apply_live_state = Mock()
    ui.executor = Mock()
    ui._on_stop_clicked()
    first = ui._pending_stop
    ui._on_stop_clicked()
    second = ui._pending_stop
    assert first != second
    ui._input_generation += 1
    ui._cancelled = False
    ui._ack_stop(first)
    assert not ui._can_execute(ui._input_generation)
    ui._ack_stop(second)
    assert ui._can_execute(ui._input_generation)
    assert not ui._can_execute(first)


def test_mascot_and_icon_sizes():
    for scale in (1, 1.25, 1.5, 2):
        image = ui_theme.resting_mascot(round(124 * scale))
        assert image.mode == "RGBA"
        assert image.getpixel((0, 0))[3] == 0
        assert image.getpixel((image.width // 3, image.height // 2))[3] == 255
        assert image.height - round(image.height * 142 / 168) < round(11 * scale)
    with Image.open(ui_theme.ART.parents[3] / "assets" / "Pikadive.ico") as icon:
        assert {(16, 16), (32, 32), (256, 256)} <= icon.ico.sizes()
