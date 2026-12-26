"""Managed SCUT settings must never send or persist provider credentials."""
from __future__ import annotations

import io
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from windows import ui_components


class Var:
    def __init__(self, *, master, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


@pytest.fixture
def managed(monkeypatch):
    monkeypatch.setenv("SKYDIVE_MANAGED_SERVER", "1")
    ui = ui_components.RichWindowsUIMixin.__new__(ui_components.RichWindowsUIMixin)
    ui._form = None
    ui.root = object()
    ui.tk = SimpleNamespace(StringVar=Var)
    ui.max_edge, ui.jpeg_quality = 1280, 58
    ui.out_queue = object()
    ui._settings_win = None
    ui._active_drawer = None
    ui._http_base = lambda: "http://127.0.0.1:18790"
    ui._load_settings_fn = MagicMock(return_value={"token": "old-secret"})
    ui._save_settings_fn = MagicMock()
    ui._refresh_form = MagicMock()
    ui._post_config = MagicMock()
    ui.ui_queue = MagicMock()
    ui.ui_language_pref = "zh-CN"
    return ui


def test_managed_form_reads_only_config_without_saved_credentials(managed, monkeypatch):
    managed._opener_ref = MagicMock()
    managed._opener_ref.open.return_value = io.BytesIO(json.dumps({
        "llm": {"model": "Qwen3.6-35B-A3B", "dialect": "qwen3", "has_api_key": True},
        "capture": {"max_edge": 1600, "jpeg_quality": 75},
    }).encode())
    monkeypatch.setattr(ui_components.threading, "Thread", lambda target, daemon: SimpleNamespace(start=target))
    managed._start_form()
    managed._load_settings_fn.assert_not_called()
    managed._opener_ref.open.assert_called_once_with("http://127.0.0.1:18790/v1/config", timeout=1.8)
    callback = managed.ui_queue.put.call_args.args[0][1]
    callback()
    assert managed._reachable
    assert managed._form["model"].get() == "Qwen3.6-35B-A3B"
    assert managed._form["token"].get() == ""
    assert managed._form["capture_max_edge"].get() == 1600


def test_managed_save_sends_only_capture_and_handles_failure(managed):
    managed._form = {key: Var(master=None, value=value) for key, value in {
        "url": "http://untrusted", "model": "other", "token": "secret",
        "asr_mode": "http", "device_target": "android",
        "capture_max_edge": "1600", "capture_jpeg_quality": "75",
    }.items()}
    managed._saving = False
    managed._save_form()
    args, kwargs = managed._post_config.call_args
    assert args == ({"capture": {"max_edge": 1600, "jpeg_quality": 75}}, None)
    managed._save_settings_fn.assert_not_called()
    kwargs["callback"](False)
    assert (managed.max_edge, managed.jpeg_quality) == (1280, 58)
    assert managed._notice == "runtime_offline"
    managed._save_form()
    managed._post_config.call_args.kwargs["callback"](True)
    assert (managed.max_edge, managed.jpeg_quality) == (1600, 75)
    assert managed._notice == "saved_synced"


def test_managed_invalid_and_quick_save_do_not_post(managed):
    managed._form = {key: Var(master=None, value=value) for key, value in {
        "capture_max_edge": "1", "capture_jpeg_quality": "75",
    }.items()}
    managed._saving = False
    managed._save_form(quick=True)
    managed._save_form()
    assert managed._notice == "saved_bad_capture"
    managed._post_config.assert_not_called()
    managed._save_settings_fn.assert_not_called()


def test_managed_fields_are_read_only_and_bilingual(managed):
    managed._sp = lambda value: value
    managed._form = {}
    managed._reachable = True
    managed._group = MagicMock(side_effect=lambda parent, key: object())
    managed._label = MagicMock()
    managed._entry = MagicMock()
    managed._capture_fields = MagicMock()
    managed._api_fields(object())
    labels = [call.args[1] for call in managed._label.call_args_list]
    assert "Qwen3.6-35B-A3B  ·  vLLM" in labels
    assert any("A800 × 2" in label for label in labels)
    assert any("SSH" in label for label in labels)
    managed._entry.assert_not_called()
    managed._capture_fields.assert_called_once()
    managed.ui_language_pref = "en"
    assert managed._managed_text("中文", "English") == "English"
