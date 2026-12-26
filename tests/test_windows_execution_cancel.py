import asyncio
import threading

from skydive_agent.actions import windows_executor as win
from skydive_agent.types import ActionCommand


def _command(verb, **args):
    return ActionCommand(verb=verb, args=args, raw=verb)


def _mock_input(monkeypatch, executor):
    monkeypatch.setattr(win, "enable_windows_dpi_awareness", lambda: None)
    monkeypatch.setattr(win, "get_windows_primary_bounds", lambda: (0, 0, 100, 100))
    monkeypatch.setattr(win, "get_windows_virtual_bounds", lambda: (0, 0, 100, 100))
    monkeypatch.setattr(win, "check_windows_uipi_target", lambda *args: (True, ""))
    monkeypatch.setattr(win.time, "sleep", lambda _: None)
    monkeypatch.setattr(executor, "_move_abs", lambda *args: None)
    monkeypatch.setattr(executor, "_mouse_input", lambda flags, *args, **kwargs: flags)


def test_drag_releases_button_when_cancelled(monkeypatch):
    executor = win.WindowsExecutor()
    _mock_input(monkeypatch, executor)
    event = threading.Event()
    sent = []

    def send(items):
        sent.extend(items)
        if win.MOUSEEVENTF_LEFTDOWN in items:
            event.set()

    monkeypatch.setattr(executor, "_send_inputs", send)
    try:
        executor._exec_win32_sync(_command("drag", x1=1, y1=1, x2=90, y2=90), None, event)
    except RuntimeError as exc:
        assert str(exc) == "Execution cancelled"
    else:
        raise AssertionError("Expected cancellation")
    assert sent == [win.MOUSEEVENTF_LEFTDOWN, win.MOUSEEVENTF_LEFTUP]


def test_typing_stops_between_batches(monkeypatch):
    executor = win.WindowsExecutor()
    _mock_input(monkeypatch, executor)
    event = threading.Event()
    batches = []
    monkeypatch.setattr(executor, "_unicode_inputs", lambda text: list(range(200)))

    def send(items):
        batches.append(items)
        event.set()

    monkeypatch.setattr(executor, "_send_inputs", send)
    try:
        executor._exec_win32_sync(_command("type", text="x"), None, event)
    except RuntimeError as exc:
        assert str(exc) == "Execution cancelled"
    else:
        raise AssertionError("Expected cancellation")
    assert len(batches) == 1 and len(batches[0]) == 64


def test_resume_does_not_revive_old_generation():
    executor = win.WindowsExecutor()
    old = executor._cancel_event
    executor.cancel_pending()
    executor.resume()
    assert old.is_set()
    assert not executor._cancel_event.is_set()


def test_stroke_releases_button_when_cancelled(monkeypatch):
    executor = win.WindowsExecutor()
    _mock_input(monkeypatch, executor)
    event = threading.Event()
    sent = []

    def send(items):
        sent.extend(items)
        if win.MOUSEEVENTF_LEFTDOWN in items:
            event.set()

    monkeypatch.setattr(executor, "_send_inputs", send)
    try:
        executor._exec_win32_sync(_command("stroke", points=[[1, 1], [90, 90]]), None, event)
    except RuntimeError as exc:
        assert str(exc) == "Execution cancelled"
    else:
        raise AssertionError("Expected cancellation")
    assert sent == [win.MOUSEEVENTF_LEFTDOWN, win.MOUSEEVENTF_LEFTUP]


def test_stop_releases_standalone_mouse_down(monkeypatch):
    executor = win.WindowsExecutor()
    _mock_input(monkeypatch, executor)
    sent = []
    monkeypatch.setattr(executor, "_send_inputs", lambda items: sent.extend(items))
    executor._exec_win32_sync(_command("mouse_down", x=1, y=1), None, executor._cancel_event)
    executor.cancel_pending()
    assert sent == [win.MOUSEEVENTF_LEFTDOWN, win.MOUSEEVENTF_LEFTUP]
    executor.cancel_pending()
    assert len(sent) == 2


def test_queued_actions_do_not_run_after_cancel_and_resume(monkeypatch):
    executor = win.WindowsExecutor()
    entered = asyncio.Event()
    release = asyncio.Event()
    calls = []

    async def fake_execute(cmd, frame, event):
        calls.append(cmd.verb)
        if cmd.verb == "first":
            entered.set()
            await release.wait()
        return win.ActionResult(command=cmd, ok=not event.is_set())

    monkeypatch.setattr(executor, "_execute", fake_execute)

    async def run():
        first = asyncio.create_task(executor.execute(_command("first"), None))
        await entered.wait()
        queued = asyncio.create_task(executor.execute(_command("queued"), None))
        await asyncio.sleep(0)
        executor.cancel_pending()
        executor.resume()
        fresh = asyncio.create_task(executor.execute(_command("fresh"), None))
        release.set()
        return await asyncio.gather(first, queued, fresh)

    results = asyncio.run(run())
    assert calls == ["first", "fresh"]
    assert [r.ok for r in results] == [False, False, True]


def test_reconnect_requires_explicit_text_to_resume():
    import queue

    from windows.miniskydive_win import MiniSkydiveWindowsClient

    client = MiniSkydiveWindowsClient.__new__(MiniSkydiveWindowsClient)
    client.executor = win.WindowsExecutor()
    client._input_generation = 0
    client._cancelled = False
    client.live_on = True
    client.ui_queue = queue.Queue()
    loop = asyncio.new_event_loop()
    client.net_loop = loop
    client.out_queue = asyncio.Queue()
    old_event = client.executor._cancel_event
    try:
        client._suspend_on_disconnect()
        assert old_event.is_set() and client._cancelled and not client.live_on
        assert client.ui_queue.get_nowait()[0] == "live_state"
        msg = {"type": "input.text.append", "data": {"text": "new task"}}
        assert not client._post_net("json", msg)
        client.out_queue = asyncio.Queue()  # A newly connected socket.
        assert client._post_net("json", msg)
        loop.run_until_complete(asyncio.sleep(0))
        assert client.out_queue.get_nowait() == ("json", msg)
        assert old_event.is_set() and not client.executor._cancel_event.is_set()
        assert not client._cancelled
    finally:
        loop.close()
