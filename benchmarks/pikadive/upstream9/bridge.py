"""Isolated Linux brain using the fresh upstream code without desktop access."""

from pathlib import Path
import json
import os
import time

import uvicorn
from skydive_agent.api import skydive_session as wire
from skydive_agent.api.server import create_app
from skydive_agent.config import load_config
from skydive_agent.types import ActionResult

SOURCE = Path(wire.__file__).resolve().parents[3]
MODEL = "Qwen3.5-9B"


class NoLocal:
    async def execute(self, cmd, frame):
        return ActionResult(
            command=cmd, ok=False, error="server_local_execution_disabled"
        )


class RemoteWindows(wire._SkydiveWireExecutor):
    def _local_executor(self):
        return NoLocal()

    async def execute(self, cmd, frame):
        session = self._session
        verb = cmd.verb.lower()
        if verb in {"open_app", "open_url", "bash", "run_bash"}:
            return ActionResult(command=cmd, ok=False, error="browser_only")
        if verb not in {"stroke", "circle", "ellipse", "mouse_down", "mouse_up"}:
            return await super().execute(cmd, frame)
        if session.mode == "dry-run" or session.runtime.cfg.agent.dry_run:
            return ActionResult(command=cmd, ok=True, simulated=True)
        target = session.latest_app_frame
        if not target or "windows_executor" not in session.client_capabilities:
            return ActionResult(command=cmd, ok=False, error="missing_browser")
        start = time.perf_counter()
        space = session.runtime.cfg.agent.coord_space
        try:
            w, h = target.width, target.height
            if verb in {"mouse_down", "mouse_up"}:
                x, y = cmd.args["x"], cmd.args["y"]
                if space == "pixel" and frame:
                    x, y = x * w / frame.width, y * h / frame.height
                command = dict(
                    verb=verb, x=wire._pixel(x, w, space), y=wire._pixel(y, h, space)
                )
            else:
                pts, _, _, _ = wire._build_ink_stroke(
                    cmd, target, space, model_frame=frame
                )
                if not 2 <= len(pts) <= 1000:
                    raise ValueError("Invalid path")
                command = dict(
                    verb="stroke",
                    points=[
                        [wire._pixel(x, w, "pixel"), wire._pixel(y, h, "pixel")]
                        for x, y in pts
                    ],
                )
        except (KeyError, ValueError, OverflowError, TypeError, ZeroDivisionError):
            return ActionResult(command=cmd, ok=False, error="bad_browser_action")
        ident = session.next_cmd_id()
        msg = dict(
            cmd_id=ident,
            line=json.dumps(command),
            seq=session.latest_app_seq,
            frame_seq=session.latest_app_seq,
            mode=session.mode,
        )
        result = await session.request_cmd(ident, msg, timeout=30.0)
        ok = bool(result and result.get("ok") is True)
        return ActionResult(
            command=cmd,
            ok=ok,
            error=None if ok else (result or {}).get("error") or "not acknowledged",
            elapsed_ms=(time.perf_counter() - start) * 1000,
        )


def config():
    cfg = load_config(SOURCE / "config.toml")
    cfg.llm.dialect = "qwen3"
    cfg.llm.model = MODEL
    cfg.llm.base_url = "http://127.0.0.1:18183/v1"
    cfg.llm.api_key_value = os.environ["VLLM_API_KEY"]
    cfg.llm.fallback_base_url = ""
    cfg.llm.timeout_s = 150
    cfg.llm.reflect_max_tokens = int(os.environ.get("BENCH_REFLECT_MAX_TOKENS", "6144"))
    cfg.context.max_tokens = 32768
    cfg.context.runs_dir = str(Path.cwd() / "runs")
    cfg.context.persistent_desktop_memory = False
    cfg.context.restore_recent_memory = False
    cfg.agent.device_target = "windows"
    cfg.agent.coord_space = os.environ.get("BENCH_COORD_SPACE", "pixel")
    if cfg.agent.coord_space not in {"pixel", "normalized"}:
        raise ValueError("Unsupported coordinate space")
    cfg.agent.dry_run = False
    cfg.agent.allow_slow_bash = False
    cfg.agent.auto_capture_screen = False
    cfg.asr.mode = "local"
    cfg.asr.local_model_dir = str(Path.home() / "skydive/models/sensevoice")
    return cfg


if __name__ == "__main__":
    assert SOURCE == Path(os.environ["UPSTREAM_ROOT"]).resolve()
    from unittest.mock import patch

    print("Source", SOURCE, "Coordinates", config().agent.coord_space, flush=True)
    with patch.object(wire, "_SkydiveWireExecutor", RemoteWindows):
        uvicorn.run(
            create_app(config()), uds=str(Path.cwd() / "brain.sock"), access_log=False
        )
