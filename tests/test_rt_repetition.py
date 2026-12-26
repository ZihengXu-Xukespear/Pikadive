"""No repeated drawing or text output just because a clock is changing."""
import asyncio
from io import BytesIO

from PIL import Image

from skydive_agent.actions.executor import CallbackExecutor
from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AppConfig, VADConfig
from skydive_agent.context.history_store import HistoryStore
from skydive_agent.types import ActionResult, ScreenFrame


def test_repeated_stroke_while_background_changes(tmp_path):
    seen = []
    cfg = AppConfig(vad=VADConfig(backend="energy"))
    cfg.agent.post_action_settle_ms = 0

    def frame(i):
        out = BytesIO()
        im = Image.new("RGB", (160,100), "white")
        im.paste((0,0,0),(0,0,min(160,8*i),10))
        im.save(out,format="JPEG")
        return ScreenFrame(jpeg_bytes=out.getvalue(),width=160,height=100,seq=i)

    class Model:
        last_usage = {}
        last_ttft_ms: float | None = 1
        n = 0

        async def reflect_low_thinking(self, messages):
            raise AssertionError("Unexpected slow reasoning")

        async def aclose(self):
            pass

        async def stream_fast_action(self, messages):
            self.n += 1
            if self.n < 5:
                yield "stroke 100 200 500 700 750 700\n"
            else:
                yield 'done "finished"\n'

    async def execute(command, screen):
        seen.append(command.verb)
        runtime.push_live_stream_update(frame=frame(len(seen)+2))
        return ActionResult(command=command,ok=True,simulated=True)

    runtime = SkyDiveRuntime(cfg,llm=Model(),asr=MockASR(),executor=CallbackExecutor(execute),
                             history=HistoryStore(tmp_path,session_id="duplicate"),frame_provider=frame)
    result = asyncio.run(runtime.submit_text("Draw a line",source="realtime"))
    assert result["status"] == "completed"
    assert seen.count("stroke") == 2
    assert sum(s.get("rejection") == "duplicate_input" for s in result["steps"]) == 2
