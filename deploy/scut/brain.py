"""Start the upstream agent on a private Unix socket on the allocated compute node."""
import os
from pathlib import Path

import uvicorn
from skydive_agent.api.server import create_app
from skydive_agent.config import load_config

if __name__ == "__main__":
    cfg = load_config(Path(__file__).parents[2] / "config.toml")
    cfg.llm.dialect = "qwen3"
    cfg.llm.base_url = "http://127.0.0.1:18182/v1"
    cfg.llm.model = "Qwen3.6-35B-A3B"
    cfg.llm.api_key_value = os.environ["VLLM_API_KEY"]
    cfg.llm.fallback_base_url = ""
    cfg.llm.timeout_s = 120
    cfg.llm.thinking_token_budget = 160
    cfg.llm.reflect_max_tokens = 1024
    cfg.context.max_tokens = 32768
    cfg.context.reserve_output_tokens = 2048
    cfg.context.runs_dir = str(Path.cwd() / "runs")
    cfg.context.persistent_desktop_memory = False
    cfg.context.restore_recent_memory = False
    cfg.agent.device_target = "windows"
    cfg.agent.adaptive_fast_verification = True
    cfg.agent.coord_space = "normalized"
    cfg.agent.dry_run = False
    cfg.agent.allow_slow_bash = False
    cfg.agent.auto_capture_screen = False
    cfg.agent.post_action_fresh_timeout_ms = 1200
    cfg.asr.mode = "local"
    cfg.asr.local_model_dir = str(Path.home() / "skydive/models/sensevoice")
    uvicorn.run(create_app(cfg), uds=str(Path.cwd() / "brain.sock"), access_log=False)
