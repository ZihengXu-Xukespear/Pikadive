import asyncio
import json
import queue
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "windows"))
import miniskydive_win as client
from skydive_agent.types import ScreenFrame


def test_stop_during_capture_does_not_submit_old_task(monkeypatch):
    instance = client.MiniSkydiveWindowsClient.__new__(client.MiniSkydiveWindowsClient)
    instance.start_paused = True
    instance.live_on = False
    instance.stop_flag = threading.Event()
    instance.ui_queue = queue.Queue()
    instance.screen_w, instance.screen_h = 800, 600
    instance.max_edge, instance.jpeg_quality = 1280, 60
    instance.ws_url = "ws://127.0.0.1/v1/session"
    instance._sync_runtime_config_from_backend = lambda: None
    monkeypatch.setenv("SKYDIVE_MANAGED_SERVER", "1")
    monkeypatch.setitem(sys.modules, "sounddevice", None)
    entered, release = threading.Event(), threading.Event()

    def capture(**kwargs):
        entered.set()
        assert release.wait(3)
        return ScreenFrame(b"jpeg", 800, 600)

    monkeypatch.setattr(client, "capture_windows_screen", capture)
    sent = []

    class Socket:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            instance.stop_flag.set()

        async def send(self, message):
            sent.append(json.loads(message) if isinstance(message, str) else message)

        def __aiter__(self):
            return self

        async def __anext__(self):
            instance.out_queue.put_nowait(("json", {"type": "input.text.append", "data": {"text": "old"}}))
            assert await asyncio.to_thread(entered.wait, 3)
            instance._input_generation += 1
            instance._cancelled = True
            release.set()
            await asyncio.sleep(.1)
            instance.stop_flag.set()
            raise StopAsyncIteration

    import websockets
    monkeypatch.setattr(websockets, "connect", lambda *args, **kwargs: Socket())
    asyncio.run(instance._network_main())
    assert [m["type"] for m in sent if isinstance(m, dict)] == ["session.create", "live.stop"]
