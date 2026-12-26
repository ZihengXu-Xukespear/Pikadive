"""Capture only the test page's Web Audio destination mix as PCM.

Install before navigation. This does not open a microphone, capture the host
desktop, read game state, or store audio. Use only for non-musical voice tasks.
The original Web Audio output path remains connected.
"""
from __future__ import annotations

import base64
import binascii
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.async_api import Page


_SCRIPT = r"""
(() => {
  if (window.__pikadiveAudioTap) return;
  const proto = AudioNode.prototype;
  const connect = proto.connect;
  const disconnect = proto.disconnect;
  const taps = new WeakMap();
  const routes = new WeakMap();
  const pendingSends = new Set();
  let enabled = true;

  function getTap(context) {
    let tap = taps.get(context);
    if (tap) return tap;
    if (typeof context.createScriptProcessor !== 'function') return null;
    const node = context.createScriptProcessor(2048, 2, 1);
    tap = {node, position: 0, previous: 0, hasPrevious: false, samples: []};
    const step = context.sampleRate / 24000;
    function send() {
      if (!tap.samples.length) return;
      const bytes = new Uint8Array(tap.samples.length * 2);
      const view = new DataView(bytes.buffer);
      tap.samples.forEach((v, i) => view.setInt16(i * 2, v, true));
      let binary = '';
      for (const b of bytes) binary += String.fromCharCode(b);
      tap.samples = [];
      const pending = window.__pikadivePcm(btoa(binary));
      if (pending && pending.then) {
        pendingSends.add(pending);
        pending.catch(() => {}).finally(() => pendingSends.delete(pending));
      }
    }
    tap.flush = send;
    node.onaudioprocess = event => {
      // Its output is silent. The page's original destination is untouched.
      for (let ch = 0; ch < event.outputBuffer.numberOfChannels; ch++)
        event.outputBuffer.getChannelData(ch).fill(0);
      if (!enabled) return;
      const input = event.inputBuffer;
      const n = input.length;
      if (!n) return;
      const channels = [];
      for (let ch = 0; ch < input.numberOfChannels; ch++)
        channels.push(input.getChannelData(ch));
      if (!channels.length) return;
      const mono = new Float32Array(n);
      for (let i = 0; i < n; i++) {
        let sum = 0;
        for (const channel of channels) sum += channel[i];
        mono[i] = sum / channels.length;
      }
      // Preserve fractional position and the final sample across callbacks.
      let p = tap.position;
      while (p < n - 1) {
        const i = Math.floor(p);
        const a = i < 0 ? (tap.hasPrevious ? tap.previous : mono[0]) : mono[i];
        const b = mono[i + 1];
        const value = Math.max(-1, Math.min(1, a + (b - a) * (p - i)));
        tap.samples.push(Math.round(value * (value < 0 ? 32768 : 32767)));
        if (tap.samples.length >= 1024) send();
        p += step;
      }
      tap.position = p - n;
      tap.previous = mono[n - 1];
      tap.hasPrevious = true;
    };
    connect.call(node, context.destination);
    taps.set(context, tap);
    allTaps.add(tap);
    return tap;
  }
  const allTaps = new Set();
  proto.connect = function(...args) {
    const result = connect.apply(this, args);
    if (!enabled || !args.length || !this.context || args[0] !== this.context.destination)
      return result;
    try {
      const tap = getTap(this.context);
      if (!tap || this === tap.node) return result;
      const output = args.length > 1 ? Number(args[1]) : 0;
      let outputs = routes.get(this);
      if (!outputs) { outputs = new Set(); routes.set(this, outputs); }
      if (!outputs.has(output)) {
        connect.call(this, tap.node, output, 0);
        outputs.add(output);
      }
    } catch (_) { /* Capture failure must not interrupt page playback. */ }
    return result;
  };
  proto.disconnect = function(...args) {
    const result = disconnect.apply(this, args);
    const outputs = routes.get(this);
    const tap = this.context && taps.get(this.context);
    if (!outputs || !tap) return result;
    let removed;
    if (!args.length || args[0] === this.context.destination && args.length === 1)
      removed = Array.from(outputs);
    else if (typeof args[0] === 'number') removed = [args[0]];
    else if (args[0] === this.context.destination) removed = [Number(args[1])];
    else return result;
    for (const output of removed) {
      if (!outputs.has(output)) continue;
      try { disconnect.call(this, tap.node, output, 0); } catch (_) {}
      outputs.delete(output);
    }
    return result;
  };
  window.__pikadiveAudioTap = {
    async stop() {
      for (const tap of allTaps) {
        tap.flush();
        tap.node.onaudioprocess = null;
        try { disconnect.call(tap.node); } catch (_) {}
      }
      enabled = false;
      await Promise.allSettled(Array.from(pendingSends));
    }
  };
})();
"""


async def install_audio(page: Page, on_pcm: Callable[[bytes], Awaitable[None]]) -> None:
    """Install a 24 kHz, mono, little-endian PCM16 callback before navigation."""
    import asyncio

    lock = asyncio.Lock()

    async def receive(_source: object, payload: str) -> None:
        if not isinstance(payload, str) or len(payload) > 8192:
            return
        try:
            pcm = base64.b64decode(payload, validate=True)
        except (ValueError, binascii.Error):
            return
        if len(pcm) % 2 == 0 and pcm:
            async with lock:
                await on_pcm(pcm)

    await page.expose_binding("__pikadivePcm", receive)
    await page.add_init_script(_SCRIPT)


async def stop_audio(page: Page) -> None:
    """Flush the last partial packet and stop the page's capture tap."""
    await page.evaluate("window.__pikadiveAudioTap?.stop()")
