"""The time-sensitive profile belongs to one explicitly requested task."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.api.skydive_session import SkydiveAppSession
from skydive_agent.config import AppConfig, VADConfig


def make_session(tmp_path):
    cfg = AppConfig(vad=VADConfig(backend="energy"))
    cfg.context.runs_dir = str(tmp_path)
    cfg.agent.dry_run = False
    asr = MagicMock()
    asr.transcribe = AsyncMock(return_value=SimpleNamespace(text="use the blue one", elapsed_ms=23))
    s = SkydiveAppSession(MagicMock(), SkyDiveRuntime(cfg, llm=MagicMock(), asr=asr))
    s.emit = AsyncMock()
    s.runtime.submit_text = AsyncMock()
    return s


def test_explicit_mode_and_restore(tmp_path):
    async def run():
        s = make_session(tmp_path)
        initial = s.runtime.cfg.vad.hangover_ms
        for command, expected in [("track this", "text"),("实时模式 跟踪", "realtime"),("/rt follow", "realtime")]:
            await s.handle_json(json.dumps({"type":"input.text.append","data":{"text":command}}))
            assert s.runtime.submit_text.await_args.kwargs["source"] == expected
            if expected == "realtime":
                assert s.runtime.submit_text.await_args.args[0] == command.split()[-1]
                assert s._tasks[s._active_task_id]["realtime"] is True
                assert s.runtime.cfg.vad.hangover_ms < initial
            await s._close_active_tasks("stopped")
            assert s.runtime.cfg.vad.hangover_ms == initial
        assert not s._rt_task_id
    asyncio.run(run())


def test_spoken_correction_retains_original_task(tmp_path):
    async def run():
        s = make_session(tmp_path)
        await s.handle_json(json.dumps({"type":"input.text.append","data":{"text":"follow", "source":"realtime"}}))
        tid = s._active_task_id
        s.runtime._state = "running"
        s.runtime.set_soft_pause(True)
        s._spawn_asr_job(b"placeholder")
        await asyncio.gather(*s._asr_tasks)
        assert s._active_task_id == tid and s.runtime.submit_text.await_count == 1
        assert s.runtime._live_speech_event.is_set() and s.runtime._resume_event.is_set()
        assert "blue" in s.runtime._live_stream_notes[-1]
        assert s.runtime.cfg.vad.hangover_ms != s.base_runtime.cfg.vad.hangover_ms
    asyncio.run(run())

def test_speech_anchor_uses_past_pixels_and_current_screen(tmp_path):
    from skydive_agent.types import ScreenFrame
    s = make_session(tmp_path)
    def frame(i):
        return ScreenFrame(jpeg_bytes=bytes([i]), width=1, height=1, seq=i, ts=100+i/10)
    s._app_frames_by_seq = {i:frame(i) for i in range(1, 9)}
    before, onset = s._speech_frames(100.65)
    assert before.seq == 5 and onset.seq == 6
    s.runtime.speech_anchors = [before, onset]
    chosen, note = s.runtime._with_speech_anchors([frame(7), frame(8)])
    assert [x.seq for x in chosen] == [5,6,8]
    assert "speech" in note and not s.runtime.speech_anchors


def test_late_asr_cannot_replace_new_task(tmp_path):
    async def run():
        s = make_session(tmp_path)
        await s._start_task("follow", source="realtime")
        s._spawn_asr_job(b"placeholder")
        await s._close_active_tasks("stopped")
        await asyncio.gather(*s._asr_tasks)
        assert s._active_task_id is None and s.runtime.submit_text.await_count == 1
    asyncio.run(run())

def test_identical_fresh_frame_updates_evidence_age(tmp_path):
    from time import time
    from skydive_agent.types import ScreenFrame
    s = make_session(tmp_path)
    rt = s.runtime
    previous = ScreenFrame(b"preserve", 2, 1, seq=11, ts=time()-10)
    now = ScreenFrame(b"preserve", 2, 1, seq=29, ts=time())
    rt._latest_frame = previous
    rt._fresh_frame_provider = AsyncMock(return_value=now)
    async def run():
        assert (await rt._realtime_check_frame(previous))[0] is None
        assert (await rt._realtime_check_frame(previous))[0] is None
        assert rt._latest_frame is not None and rt._latest_frame.ts == now.ts
        assert rt._latest_frame.seq == previous.seq
        rt._fresh_frame_provider.assert_awaited_once()
    asyncio.run(run())

def test_guarded_countdown_does_not_end_ongoing_task(tmp_path):
    from skydive_agent.types import ActionResult, ScreenFrame
    from skydive_agent.actions.executor import CallbackExecutor

    async def run():
        s = make_session(tmp_path)
        rt = s.runtime
        del rt.submit_text
        rt.cfg.agent.dry_run = True
        rt._frame_provider = lambda seq: ScreenFrame(b"test", 8, 8, seq=seq)
        calls = []
        class Policy:
            last_usage = {}
            last_ttft_ms = 5
            async def stream_fast_action(self, messages):
                yield 'done "finished"\n' if calls else "click 400 500\n"
            async def reflect_low_thinking(self, messages):
                raise AssertionError
            async def aclose(self):
                pass
        rt.llm = Policy()
        async def execute(cmd, frame):
            calls.append(cmd.verb)
            if cmd.verb == "click":
                return ActionResult(command=cmd,ok=False,error="automatic_transition")
            return ActionResult(command=cmd,ok=True)
        rt.executor = CallbackExecutor(execute)
        result = await rt.submit_text("finish the task",source="realtime")
        assert result["status"] == "completed" and calls == ["click","done"]
    asyncio.run(run())

def test_spoken_handoff_requires_an_explicit_return(tmp_path):
    async def run():
        s = make_session(tmp_path)
        await s._start_task("Edit the document while I advise you", source="realtime")
        s.runtime._state = "running"

        async def say(text):
            s.runtime.asr.transcribe.return_value = SimpleNamespace(text=text,elapsed_ms=5)
            s._spawn_asr_job(b"placeholder")
            await asyncio.gather(*s._asr_tasks)

        for hold,release in [("Let me take over, hands off.", "Back to you, keep the edits."),
                             ("先别动，我来操作", "交给你了，继续操作")]:
            await say(hold)
            assert not s.runtime._resume_event.is_set()
            await say("To you")
            assert not s.runtime._resume_event.is_set()
            await say("Use a different background")
            await say("...")
            assert not s.runtime._resume_event.is_set()
            await say(release)
            assert s.runtime._resume_event.is_set() and s._active_task_id == "1"
        await say("I said the words hands off")
        assert s.runtime._resume_event.is_set()
        await say("I will take over")
        await s.handle_json(json.dumps({"type":"computer.input.nack","data":{"scope":"escape"}}))
        assert not s._rt_handoff and s._rt_task_id is None
    asyncio.run(run())


def test_quality_first_keeps_review_for_ordered_recall_and_assignment_changes(tmp_path):
    async def run():
        s = make_session(tmp_path)
        for command, review in [
            ("先记住姓名和订单的对应关系，稍后按更新后的要求核对", True),
            ("Remember each pair and apply the updated instructions", True),
            ("从连续播放的图片中选出语音开始前的上一张", True),
            ("Select the previous image from the slideshow when I speak", True),
            ("Track the moving target", False),
            ("Remember the colors. When a pair arrives, the color changes.", False),
            ("按最新要求更新表格，再切换到下一张工作表", False),
            ("Remember each pair of changes. Let me take over during editing.", False),
        ]:
            await s._start_task(command, source="realtime")
            task = s._tasks[s._active_task_id]
            assert bool(task.get("review")) == review
            assert s.runtime.submit_text.await_args.kwargs["source"] == ("text" if review else "realtime")
            assert s.runtime.submit_text.await_args.args == (command,)
            assert bool(s._rt_task_id) is not review
            await s._close_active_tasks("stopped")
        await s._start_task("Track the moving target", source="text")
        assert s.runtime.submit_text.await_args.kwargs["source"] == "text"
    asyncio.run(run())
