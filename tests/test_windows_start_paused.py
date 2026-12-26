import sys
import asyncio
import json
import queue
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "windows"))
import miniskydive_win as client


def test_start_paused_is_passed_to_client(monkeypatch):
    calls = []

    class FakeClient:
        def __init__(self, url, **kwargs):
            calls.append((url, kwargs))

        def run(self):
            pass

    monkeypatch.setattr(client, "MiniSkydiveWindowsClient", FakeClient)
    monkeypatch.setattr(client, "_load_tk_or_fallback", lambda _: (None, False))
    monkeypatch.setattr(sys, "argv", ["miniskydive_win.py", "--start-paused"])
    client.main()
    assert calls[0][1]["start_paused"] is True


def test_default_preserves_upstream_live_start(monkeypatch):
    calls = []

    class FakeClient:
        def __init__(self, url, **kwargs):
            calls.append(kwargs)

        def run(self):
            pass

    monkeypatch.setattr(client, "MiniSkydiveWindowsClient", FakeClient)
    monkeypatch.setattr(client, "_load_tk_or_fallback", lambda _: (None, False))
    monkeypatch.setattr(sys, "argv", ["miniskydive_win.py"])
    client.main()
    assert calls[0]["start_paused"] is False


def test_paused_network_sends_only_requested_frame_and_resets_on_disconnect(monkeypatch):
    instance = client.MiniSkydiveWindowsClient.__new__(client.MiniSkydiveWindowsClient)
    instance.start_paused = True
    instance.live_on = False
    instance.stop_flag = threading.Event()
    instance.ui_queue = queue.Queue()
    instance.screen_w, instance.screen_h = 800, 600
    instance.max_edge, instance.jpeg_quality = 1280, 60
    instance.ws_url = "ws://127.0.0.1:8790/v1/session"
    instance._sync_runtime_config_from_backend = lambda: None
    hydrated = []
    instance._hydrate_saved_settings_to_backend = lambda: hydrated.append(True)
    monkeypatch.setenv("SKYDIVE_MANAGED_SERVER", "1")
    monkeypatch.setitem(sys.modules, "sounddevice", None)
    captures = []
    # FramePublisher uses dataclasses.replace.
    from skydive_agent.types import ScreenFrame
    frame = ScreenFrame(b"test-jpeg", 800, 600)

    def capture(**kwargs):
        captures.append(kwargs)
        return frame

    monkeypatch.setattr(client, "capture_windows_screen", capture)
    sent = []
    passive_captures = []

    class Socket:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            instance.stop_flag.set()
            return False

        async def send(self, message):
            sent.append(json.loads(message) if isinstance(message, str) else message)

        def __aiter__(self):
            return self

        async def __anext__(self):
            # Let the screen loop run past its normal capture interval.
            await asyncio.sleep(0.35)
            passive_captures.extend(captures)
            instance.out_queue.put_nowait(("json", {"type": "input.text.append", "data": {"text": "hello"}}))
            for _ in range(100):
                if any(isinstance(m, dict) and m.get("type") == "input.text.append" for m in sent):
                    break
                await asyncio.sleep(0.01)
            instance.live_on = True  # Simulate a live session being disconnected.
            instance.stop_flag.set()
            raise StopAsyncIteration

    import websockets
    monkeypatch.setattr(websockets, "connect", lambda *args, **kwargs: Socket())
    asyncio.run(instance._network_main())
    kinds = [m.get("type") if isinstance(m, dict) else "binary" for m in sent]
    assert kinds == ["session.create", "live.stop", "binary", "media.frame.meta", "input.text.append"]
    assert len(captures) == 1
    assert not passive_captures
    assert not hydrated
    assert instance.live_on is False
    assert instance.out_queue is None
