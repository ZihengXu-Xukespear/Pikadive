"""Explicit realtime capture stays scoped to one acknowledged task."""
import asyncio
import io
import json
import queue
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "windows"))
import miniskydive_win as client


def make_client():
    obj = client.MiniSkydiveWindowsClient.__new__(client.MiniSkydiveWindowsClient)
    obj.live_on = False
    obj.start_paused = True
    obj.stop_flag = threading.Event()
    obj.ui_queue = queue.Queue()
    obj.net_loop = None
    obj.out_queue = None
    obj._live_state_event = None
    return obj


@pytest.mark.parametrize(("text", "body"), [
    ("/rt task", "task"), (" /RT  做任务 ", "做任务"), ("/rt\nnext", "next"),
])
def test_explicit_command(text, body):
    assert client._parse_realtime_text(text) == (body, "realtime")


@pytest.mark.parametrize("text", ["hello", "/rtfoo task", "/rt", "/rt  "])
def test_ordinary_text_and_empty_command(text):
    expected = ("", "realtime") if text.strip() == "/rt" else (text.strip(), None)
    assert client._parse_realtime_text(text) == expected


def test_submit_sends_source_and_strips_prefix():
    obj = make_client()
    class Entry:
        def get(self):
            return "/rt 持续追踪"
        def delete(self, *_):
            pass
    obj.entry = Entry()
    sent = []
    obj._post_net = lambda kind, payload: sent.append((kind, payload)) or True
    obj._on_submit_text()
    assert sent == [("json", {"type": "input.text.append", "data": {"text": "持续追踪", "source": "realtime"}})]


def test_task_lifecycle_and_late_events():
    obj = make_client()
    active = {"task_id": 4, "state": "active", "realtime": True}
    obj._update_realtime_task(active)
    assert not obj._realtime_enabled()  # No user submission yet.
    obj._realtime_armed = True
    obj._update_realtime_task(active)
    assert obj._realtime_enabled()
    obj._update_realtime_task({"task_id": 3, "state": "done"})
    assert obj._realtime_enabled()
    obj._update_realtime_task({"task_id": 5, "state": "active", "realtime": False})
    assert not obj._realtime_enabled()
    obj._realtime_armed = True
    obj._update_realtime_task(active)  # Old task cannot reacquire the camera.
    assert not obj._realtime_enabled()
    obj._update_realtime_task({"task_id": 6, "state": "active", "realtime": True})
    assert obj._realtime_enabled()
    obj._update_realtime_task({"task_id": 6, "state": "stopped"})
    assert not obj._realtime_enabled()
    assert not obj.live_on


@pytest.mark.parametrize("reason", ["pause", "disconnect"])
def test_pause_and_disconnect_revoke_realtime(reason):
    obj = make_client()
    obj._realtime_armed = True
    obj._update_realtime_task({"task_id": 1, "state": "active", "realtime": True})
    assert obj._realtime_enabled()
    if reason == "pause":
        obj._clear_realtime()
    else:
        obj.executor = type("Executor", (), {"cancel_pending": lambda self: None})()
        obj._suspend_on_disconnect()
    assert not obj._realtime_enabled()
    obj._update_realtime_task({"task_id": 1, "state": "active", "realtime": True})
    assert not obj._realtime_enabled()


def test_realtime_sampling_deadline_accounts_for_capture_time():
    assert client._realtime_delay(10.0, 10.03) == pytest.approx(.055)
    assert client._realtime_delay(10.0, 10.12) == 0
    assert client.REALTIME_INTERVAL == pytest.approx(.085)
    assert client.REALTIME_CHANGE_THRESHOLD < .005


def test_network_capture_is_scoped_and_never_opens_microphone(monkeypatch):
    from PIL import Image
    from skydive_agent.types import ScreenFrame
    import websockets

    from unittest.mock import AsyncMock
    guard = SimpleNamespace(start=AsyncMock(return_value=True),close=AsyncMock())
    monkeypatch.setattr(client, "TransitionGuard", lambda:guard)
    obj = make_client()
    obj.screen_w, obj.screen_h = 800, 600
    obj.max_edge, obj.jpeg_quality = 1280, 58
    obj.ws_url = "ws://127.0.0.1/v1/session"
    obj.session_id = ""
    obj._sync_runtime_config_from_backend = lambda: None
    obj._hydrate_saved_settings_to_backend = lambda: None
    obj.executor = SimpleNamespace(resume=lambda: None, cancel_pending=lambda: None)
    monkeypatch.delenv("SKYDIVE_MANAGED_SERVER", raising=False)
    audio_opened = []
    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(
        query_devices=lambda **_: {}, RawInputStream=lambda **_: audio_opened.append(True),
    ))
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), "white").save(buf, format="JPEG")
    frame = ScreenFrame(buf.getvalue(), 800, 600)
    captures, messages = [], []

    def capture(**_):
        captures.append(True)
        return frame

    monkeypatch.setattr(client, "capture_windows_screen", capture)

    class Socket:
        step = 0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def send(self, message):
            messages.append(json.loads(message) if isinstance(message, str) else message)

        def __aiter__(self):
            return self

        async def __anext__(self):
            self.step += 1
            if self.step == 1:
                await asyncio.sleep(.15)
                assert not captures
                assert obj._post_net("json", {"type": "input.text.append", "data": {
                    "text": "track the screen", "source": "realtime",
                }})
                for _ in range(100):
                    if any(isinstance(m, dict) and m.get("type") == "input.text.append" for m in messages):
                        break
                    await asyncio.sleep(.01)
                else:
                    raise AssertionError("Text was not sent")
                assert len(captures) == 1  # Paused submission's baseline.
                return json.dumps({"type": "task.updated", "data": {
                    "task_id": 1, "state": "active", "realtime": True,
                }})
            if self.step == 2:
                for _ in range(100):
                    if len(captures) >= 4:
                        break
                    await asyncio.sleep(.01)
                assert len(captures) >= 4
                # An unchanged screen is sampled repeatedly but published once.
                frames = [m for m in messages if isinstance(m, dict) and m.get("type") == "media.frame.meta"]
                assert len(frames) == 2
                return json.dumps({"type": "task.updated", "data": {"task_id": 1, "state": "done"}})
            if self.step == 3:
                await asyncio.sleep(.12)
                count = len(captures)
                await asyncio.sleep(.20)
                assert len(captures) == count
                obj.stop_flag.set()
                raise StopAsyncIteration
            raise StopAsyncIteration

    monkeypatch.setattr(websockets, "connect", lambda *_, **__: Socket())
    asyncio.run(asyncio.wait_for(obj._network_main(), timeout=5))
    guard.close.assert_awaited_once()
    assert not audio_opened
    assert not obj.live_on
    assert not obj._realtime_enabled()
