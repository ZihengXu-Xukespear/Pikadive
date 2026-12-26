"""Regression tests for the opt-in real-time action loop."""
import asyncio
import io
import time

from PIL import Image
import pytest

from skydive_agent.actions.executor import CallbackExecutor
from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AppConfig, VADConfig
from skydive_agent.context.history_store import HistoryStore
from skydive_agent.types import ActionResult, ScreenFrame


@pytest.fixture(autouse=True)
def short_post_action_wait(monkeypatch):
    monkeypatch.setattr("skydive_agent.agent.runtime._REALTIME_POST_ACTION_WAIT_S", 0.001)


def test_realtime_frame_guard_thresholds():
    def picture(color, ts):
        image = io.BytesIO()
        Image.new("RGB", (320, 200), color).save(image, format="JPEG")
        return ScreenFrame(jpeg_bytes=image.getvalue(), width=320, height=200, ts=ts)

    guard = SkyDiveRuntime._realtime_frame_guard
    assert guard(None, None, 100) == "stream_stale"
    assert guard(picture("white", 90), picture("white", 96), 100) == "stream_stale"
    assert guard(picture("white", 94), picture("white", 99), 100) is None
    assert guard(picture("white", 94), picture("black", 99), 100) == "scene_changed"
    assert guard(picture("white", 98), picture("black", 99), 100) is None
    assert guard(picture("white", 98), picture("white", 105), 100) == "stream_stale"


def test_realtime_rejects_disconnected_stream_but_allows_release(tmp_path):
    image = io.BytesIO()
    Image.new("RGB", (320, 200), "white").save(image, format="JPEG")
    old = ScreenFrame(jpeg_bytes=image.getvalue(), width=320, height=200, ts=time.time() - 10)
    actions = []

    class Script(ActionStream):
        async def stream_fast_action(self, messages):
            self.count += 1
            yield "mouse_up 100 200\n" if self.count == 1 else "click 100 200\n"

    async def execute(cmd, frame):
        actions.append(cmd.verb)
        return ActionResult(command=cmd, ok=True, simulated=True)

    rt = make_runtime(tmp_path, Script(2), execute, frame_provider=lambda seq: old)
    result = asyncio.run(rt.submit_text("release then click", source="realtime"))
    assert result["status"] == "stream_stale", result
    assert actions == ["mouse_up"]


def test_realtime_refreshes_before_rejecting_old_decision(tmp_path):
    def picture(color, ts):
        image = io.BytesIO()
        Image.new("RGB", (320, 200), color).save(image, format="JPEG")
        return ScreenFrame(jpeg_bytes=image.getvalue(), width=320, height=200, ts=ts)

    old = picture("white", time.time() - 10)
    fresh = picture("black", time.time())
    captures = []
    actions = []

    class Script(ActionStream):
        async def stream_fast_action(self, messages):
            self.count += 1
            yield "click 100 200\n" if self.count <= 2 else 'done "finished"\n'

    async def execute(cmd, frame):
        actions.append(cmd.verb)
        return ActionResult(command=cmd, ok=True, simulated=True)

    rt = make_runtime(tmp_path, Script(2), execute, frame_provider=lambda seq: old)

    async def request(seq):
        captures.append(seq)
        return fresh

    rt._fresh_frame_provider = request
    result = asyncio.run(rt.submit_text("click", source="realtime"))
    assert result["status"] == "completed", result
    assert captures and actions == ["click", "done"]
    assert result["steps"][0]["rejection"] == "scene_changed"


def test_realtime_allows_old_decision_when_refreshed_scene_is_unchanged(tmp_path):
    image = io.BytesIO()
    Image.new("RGB", (320, 200), "white").save(image, format="JPEG")
    data = image.getvalue()
    old = ScreenFrame(jpeg_bytes=data, width=320, height=200, ts=time.time() - 10)
    fresh = ScreenFrame(jpeg_bytes=data, width=320, height=200, ts=time.time())
    actions = []

    class Script(ActionStream):
        async def stream_fast_action(self, messages):
            self.count += 1
            yield "click 100 200\n" if self.count == 1 else 'done "finished"\n'

    async def execute(cmd, frame):
        actions.append(cmd.verb)
        return ActionResult(command=cmd, ok=True, simulated=True)

    rt = make_runtime(tmp_path, Script(1), execute, frame_provider=lambda seq: old)

    async def request(seq):
        return fresh

    rt._fresh_frame_provider = request
    result = asyncio.run(rt.submit_text("click", source="realtime"))
    assert result["status"] == "completed", result
    assert actions == ["click", "done"]


class ActionStream:
    last_usage = {}
    last_ttft_ms = 1.0

    def __init__(self, steps):
        self.count = 0
        self.steps = steps
        self.reflections = 0

    async def stream_fast_action(self, messages):
        self.count += 1
        if self.count <= self.steps:
            yield f"move {self.count} 100\n"
        else:
            yield 'done "finished"\n'

    async def reflect_low_thinking(self, messages):
        self.reflections += 1
        raise AssertionError("real-time turns should not invoke a slow verifier")

    async def aclose(self):
        pass


def make_runtime(tmp_path, llm, callback, frame_provider=None):
    cfg = AppConfig(vad=VADConfig(backend="energy"))
    cfg.agent.post_action_settle_ms = 0
    if frame_provider is None:
        image = io.BytesIO()
        Image.new("RGB", (320, 200), "white").save(image, format="JPEG")
        data = image.getvalue()
        def frame_provider(seq):
            return ScreenFrame(jpeg_bytes=data, width=320, height=200, seq=seq, ts=time.time())
    return SkyDiveRuntime(
        cfg, llm=llm, asr=MockASR(), executor=CallbackExecutor(callback),
        history=HistoryStore(tmp_path, session_id="realtime"), frame_provider=frame_provider,
    )


def test_realtime_can_run_beyond_normal_task_limit_without_reflection(tmp_path):
    actions = []

    async def execute(cmd, frame):
        actions.append(cmd)
        return ActionResult(command=cmd, ok=True, simulated=True)

    llm = ActionStream(45)
    rt = make_runtime(tmp_path, llm, execute)
    result = asyncio.run(rt.submit_text("observe and act", source="realtime"))
    assert result["status"] == "completed", result
    assert len([c for c in actions if c.verb == "move"]) == 45
    assert llm.reflections == 0


def test_realtime_stops_repeated_action_on_unchanged_screen(tmp_path):
    class Repeating(ActionStream):
        async def stream_fast_action(self, messages):
            self.count += 1
            yield "click 100 200\n"

    async def execute(cmd, frame):
        return ActionResult(command=cmd, ok=True, simulated=True)

    llm = Repeating(99)
    image = io.BytesIO()
    Image.new("RGB", (320, 200), "white").save(image, format="JPEG")
    frame = ScreenFrame(jpeg_bytes=image.getvalue(), width=320, height=200, ts=time.time())
    rt = make_runtime(tmp_path, llm, execute, frame_provider=lambda seq: frame)
    result = asyncio.run(rt.submit_text("observe and act", source="realtime"))
    assert result["status"] == "stalled", result
    assert llm.count <= 4
    assert llm.reflections == 0


def test_realtime_waits_are_not_treated_as_stalls(tmp_path):
    class Waiting(ActionStream):
        async def stream_fast_action(self, messages):
            self.count += 1
            yield "wait 50\n" if self.count <= 10 else 'done "finished"\n'

    async def execute(cmd, frame):
        return ActionResult(command=cmd, ok=True, simulated=True)

    llm = Waiting(10)
    rt = make_runtime(tmp_path, llm, execute)
    result = asyncio.run(rt.submit_text("observe", source="realtime"))
    assert result["status"] == "completed", result
    assert llm.count == 11


def test_realtime_repeated_action_is_allowed_when_screen_changes(tmp_path):
    def frame(color):
        image = io.BytesIO()
        Image.new("RGB", (320, 200), color).save(image, format="JPEG")
        return ScreenFrame(jpeg_bytes=image.getvalue(), width=320, height=200, ts=time.time())

    class Repeating(ActionStream):
        async def stream_fast_action(self, messages):
            self.count += 1
            yield "click 100 200\n" if self.count <= 5 else 'done "finished"\n'

    initial = frame("white")
    actions = []

    async def execute(cmd, current):
        if cmd.verb == "click":
            actions.append(cmd)
            rt.push_live_stream_update(frame=frame((len(actions) * 35, 40, 100)))
        return ActionResult(command=cmd, ok=True, simulated=True)

    rt = make_runtime(tmp_path, Repeating(5), execute, frame_provider=lambda seq: initial)
    result = asyncio.run(rt.submit_text("observe and act", source="realtime"))
    assert result["status"] == "completed", result
    assert len(actions) == 5


def test_realtime_discards_queued_action_when_speech_arrives(tmp_path):
    class Interrupted(ActionStream):
        def __init__(self):
            super().__init__(2)
            self.messages = []

        async def stream_fast_action(self, messages):
            self.count += 1
            self.messages.append(messages)
            yield "click 100 200\n" if self.count == 1 else 'done "finished"\n'

    actions = []

    async def execute(cmd, frame):
        actions.append(cmd.verb)
        return ActionResult(command=cmd, ok=True, simulated=True)

    llm = Interrupted()
    rt = make_runtime(tmp_path, llm, execute)

    def interrupt(ev):
        if ev.type == "action.emit" and ev.data.get("verb") == "click":
            rt.push_live_stream_update(speech="Stop clicking")

    rt.on_event(interrupt)
    result = asyncio.run(rt.submit_text("click", source="realtime"))
    assert result["status"] == "completed", result
    assert "click" not in actions
    assert llm.count == 2
    assert "Stop clicking" in str(llm.messages[1])


def test_realtime_cancels_inflight_generation_on_speech(tmp_path):
    closed = []

    class Interrupted(ActionStream):
        async def stream_fast_action(self, messages):
            self.count += 1
            if self.count == 1:
                try:
                    rt.push_live_stream_update(speech="New instruction")
                    await asyncio.sleep(30)
                finally:
                    closed.append(True)
            else:
                yield 'done "finished"\n'

    async def execute(cmd, frame):
        assert cmd.verb == "done"
        return ActionResult(command=cmd, ok=True, simulated=True)

    llm = Interrupted(0)
    rt = make_runtime(tmp_path, llm, execute)
    result = asyncio.run(rt.submit_text("observe", source="realtime"))
    assert result["status"] == "completed", result
    assert llm.count == 2 and closed == [True]


def test_realtime_repeats_latest_speech_after_context_eviction(tmp_path):
    class LongRun(ActionStream):
        async def stream_fast_action(self, messages):
            self.count += 1
            self.last_messages = messages
            if self.count == 1:
                rt.push_live_stream_update(speech="Keep going to the blue button")
                await asyncio.sleep(30)
            elif self.count < 81:
                yield f"move {self.count} 100\n"
            else:
                yield 'done "finished"\n'

    async def execute(cmd, frame):
        return ActionResult(command=cmd, ok=True, simulated=True)

    llm = LongRun(80)
    rt = make_runtime(tmp_path, llm, execute)
    rt.memory.set_server_max_model_len(12000)
    result = asyncio.run(rt.submit_text("observe and act", source="realtime"))
    assert result["status"] == "completed", result
    assert result["context"]["evicted_turns"] > 0
    assert "Keep going to the blue button" in str(llm.last_messages[-1])

def test_one_slow_stream_does_not_stall_the_whole_task(tmp_path, monkeypatch):
    from skydive_agent.agent import runtime as engine
    monkeypatch.setattr(engine, "_REALTIME_DECISION_S", .08)
    executed = []
    closed = asyncio.Event()

    class LateModel(ActionStream):
        async def stream_fast_action(self, messages):
            self.count += 1
            if self.count == 1:
                try:
                    yield "click 444"
                    await asyncio.sleep(30)
                    yield " 888\n"
                finally:
                    closed.set()
            else:
                yield 'done "stopped safely"\n'

    async def action(command, frame):
        executed.append(command.verb)
        return ActionResult(command=command,ok=True,simulated=True)

    rt = make_runtime(tmp_path,LateModel(1),action)
    async def run():
        return await asyncio.wait_for(rt.submit_text("Observe",source="realtime"), timeout=2)
    result = asyncio.run(run())
    assert result["status"] == "completed" and closed.is_set()
    assert result["steps"][0]["rejection"] == "decision_timeout"
    assert "click" not in executed


@pytest.mark.parametrize("goal,expected", [("Track that object", False), ("Keep track of changes", True)])
def test_visual_tracking_uses_first_prompt_without_marker_coordinates(tmp_path, goal, expected):
    notes = []
    actions = []

    class Script(ActionStream):
        async def stream_fast_action(self, messages):
            self.count += 1
            assert "Visual tracker:" not in str(messages)
            notes.append("During an automatic transition" in str(messages))
            yield "move 80 90\n" if self.count == 1 else 'done "finished"\n'

    async def execute(cmd, frame):
        actions.append(cmd.verb)
        return ActionResult(command=cmd, ok=True, simulated=True)

    rt = make_runtime(tmp_path, Script(1), execute)
    result = asyncio.run(rt.submit_text(goal, source="realtime"))
    assert result["status"] == "completed"
    assert notes == [expected, expected]
    assert actions == ["move", "done"]
