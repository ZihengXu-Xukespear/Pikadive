"""Audio capture tests. The browser test uses silence and is opt-in."""
import asyncio
import base64
import os
from typing import Any, cast

import pytest

from arena_audio import install_audio, stop_audio


def test_callback_accepts_only_pcm16_packets():
    class Page:
        async def expose_binding(self, name, callback):
            self.name, self.callback = name, callback

        async def add_init_script(self, script):
            self.script = script

    async def run():
        page, packets = Page(), []

        async def receive(pcm):
            packets.append(pcm)

        await install_audio(cast(Any, page), receive)
        assert page.name == "__pikadivePcm"
        assert "AudioNode.prototype" in page.script
        await page.callback({}, "not base64!")
        await page.callback({}, base64.b64encode(b"x").decode())
        await page.callback({}, "A" * 9000)
        pcm = b"\x00\x00\x01\x00"
        await page.callback({}, base64.b64encode(pcm).decode())
        assert packets == [pcm]

    asyncio.run(run())


@pytest.mark.skipif(os.environ.get("PIKADIVE_AUDIO_BROWSER_TEST") != "1",
                    reason="opt-in isolated Chromium silence test")
def test_browser_captures_silence_without_microphone():
    playwright = pytest.importorskip("playwright.async_api")
    from arena_run import chromium_path

    async def run():
        packets = []
        captured = asyncio.Event()

        async def receive(pcm):
            packets.append(pcm)
            captured.set()

        async with playwright.async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True, executable_path=chromium_path(),
                args=["--mute-audio", "--autoplay-policy=no-user-gesture-required"])
            try:
                page = await browser.new_page()
                await install_audio(page, receive)
                await page.goto("about:blank")
                await page.evaluate("""async () => {
                  const ctx = new AudioContext();
                  await ctx.resume();
                  const source = ctx.createBufferSource();
                  source.buffer = ctx.createBuffer(1, ctx.sampleRate, ctx.sampleRate);
                  source.connect(ctx.destination);
                  source.start();
                  window.silentFixture = {source,ctx};
                }""")
                # Browser startup under load can exceed a fixed quarter-second.
                await asyncio.wait_for(captured.wait(), timeout=5)
                await page.evaluate("""async () => {
                  const {source,ctx} = window.silentFixture;
                  source.disconnect(ctx.destination);
                  await ctx.close();
                }""")
                await stop_audio(page)
                assert packets and all(len(p) % 2 == 0 and not any(p) for p in packets)
            finally:
                await browser.close()

    asyncio.run(run())
