"""Local smoke checks. No SSH, desktop session, GPU or robot is started."""

from pathlib import Path
import runpy
from unittest.mock import MagicMock, patch
import socket
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy" / "portable"


def test_tunnel_is_local_and_desktop_starts_paused(monkeypatch):
    entry = runpy.run_path(str(DEPLOY / "windows-client.py"))
    monkeypatch.setattr(sys, "argv", ["windows-client.py", "tester@host"])
    monkeypatch.setattr(socket, "SO_EXCLUSIVEADDRUSE", 0, raising=False)
    ssh, companion = MagicMock(), MagicMock()
    ssh.poll.return_value = None
    companion.wait.return_value = 0
    api = MagicMock()
    api.open.return_value.__enter__.return_value.read.return_value = (
        b'{"model":"Qwen3.6-35B-A3B","llm":{"dialect":"qwen3"}}'
    )
    entry["main"].__globals__["HTTP"] = api
    with patch("socket.socket"), patch.object(subprocess, "Popen", side_effect=[ssh, companion]) as launch:
        assert entry["main"]() == 0
    tunnel, desktop = launch.call_args_list
    assert "127.0.0.1:18790:127.0.0.1:8790" in tunnel.args[0]
    assert "StrictHostKeyChecking=yes" in tunnel.args[0]
    assert "--start-paused" in desktop.args[0]
    assert desktop.kwargs["env"]["SKYDIVE_MANAGED_SERVER"] == "1"
    assert "127.0.0.1" in desktop.kwargs["env"]["NO_PROXY"]
    ssh.terminate.assert_called_once()


def test_brain_is_local_and_does_not_run_shell(monkeypatch):
    entry = runpy.run_path(str(DEPLOY / "brain.py"))
    monkeypatch.setenv("VLLM_API_KEY", "unit-test")
    scope = entry["main"].__globals__
    app = MagicMock()
    with patch.dict(scope, create_app=app), patch("uvicorn.run") as serve:
        entry["main"]()
    cfg = app.call_args.args[0]
    assert cfg.llm.dialect == "qwen3"
    assert cfg.agent.device_target == "windows"
    assert not cfg.agent.allow_slow_bash
    assert serve.call_args.kwargs["host"] == "127.0.0.1"
    assert serve.call_args.kwargs["port"] == 8790
