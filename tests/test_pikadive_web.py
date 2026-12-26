from html.parser import HTMLParser

from starlette.testclient import TestClient

from skydive_agent.agent.runtime import SkyDiveRuntime
from skydive_agent.api import server
from skydive_agent.api.console_ui import CONSOLE_HTML
from skydive_agent.audio.asr import MockASR
from skydive_agent.config import AppConfig, VADConfig


def test_console_controls_remain_available_in_conversation_and_settings():
    class Controls(HTMLParser):
        def __init__(self):
            super().__init__()
            self.tags = {}

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if "id" in attrs:
                self.tags[attrs["id"]] = (tag, attrs)

    controls = Controls()
    controls.feed(CONSOLE_HTML.split("<script>", 1)[0])
    for name, tag in {
        "targetSelect": "select",
        "serialSelect": "select",
        "refreshDevBtn": "button",
        "micBtn": "button",
        "stopBtn": "button",
        "promptInput": "input",
        "sendBtn": "button",
    }.items():
        assert controls.tags[name][0] == tag
    assert controls.tags["micBtn"][1]["aria-pressed"] == "false"
    assert controls.tags["logBox"][1]["role"] == "log"
    assert '<details class="settings">' in CONSOLE_HTML
    assert '<summary>设备设置</summary>' in CONSOLE_HTML
    assert 'micBtn.setAttribute("aria-pressed", "true")' in CONSOLE_HTML
    assert 'micBtn.setAttribute("aria-pressed", "false")' in CONSOLE_HTML


def test_web_brand_and_optional_character_asset(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "__file__", str(tmp_path / "server.py"))
    runtime = SkyDiveRuntime(AppConfig(vad=VADConfig(backend="energy")), asr=MockASR(""))
    client = TestClient(server.create_app(runtime=runtime))
    try:
        for path in ("/console", "/phone"):
            response = client.get(path)
            assert response.status_code == 200
            assert "<title>Pikadive</title>" in response.text
            assert 'src="/volt.png"' in response.text
            assert 'live: false' in response.text
            assert '语音已暂停' in response.text
            assert '!e.isComposing' in response.text
        assert client.get("/volt.png").status_code == 404
        (tmp_path / "volt.png").write_bytes(b"test-image")
        response = client.get("/volt.png")
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        assert response.content == b"test-image"
    finally:
        client.close()


def test_web_screenshot_marks_only_empty_fallback(monkeypatch):
    runtime = SkyDiveRuntime(AppConfig(vad=VADConfig(backend="energy")), asr=MockASR(""))

    def unavailable(**_kwargs):
        raise RuntimeError("no desktop")

    monkeypatch.setattr(runtime, "_capture_native_screen", unavailable)
    with TestClient(server.create_app(runtime=runtime)) as client:
        response = client.get("/v1/device/screenshot.jpg")
        assert response.status_code == 200
        assert response.headers["X-Pikadive-Frame"] == "empty"
        assert response.headers["content-type"] == "image/jpeg"
        assert "等待桌面画面" in client.get("/console").text
