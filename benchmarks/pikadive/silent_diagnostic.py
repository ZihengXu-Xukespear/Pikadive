"""Isolated, silent visual diagnostics for B2/E1. Never use as an audio score."""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import math
import os
import sys
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import arena_run


# Installed in every frame before page scripts. No native audio objects are retained.
SILENT_INIT = r"""(() => {
  'use strict';
  const deny = () => { throw new Error('Audio and media disabled in visual diagnostics'); };
  const lock = (obj, key, value) => {
    if (obj) Object.defineProperty(obj, key, {value, writable: false, configurable: false});
  };
  class EmptyParam {
    get value() { return 0; }
    set value(_) {}
    setValueAtTime() { return this; }
    linearRampToValueAtTime() { return this; }
    exponentialRampToValueAtTime() { return this; }
    setTargetAtTime() { return this; }
    setValueCurveAtTime() { return this; }
    cancelScheduledValues() { return this; }
    cancelAndHoldAtTime() { return this; }
  }
  class EmptyNode {
    constructor() {
      for (const key of ['frequency','detune','gain','Q','pan','delayTime','threshold',
                         'knee','ratio','attack','release']) this[key] = new EmptyParam();
    }
    connect(target) { return target; }
    disconnect() {}
    start() {}
    stop() {}
    set type(_) {}
    get type() { return ''; }
  }
  class EmptyContext {
    constructor() { this.destination = new EmptyNode(); }
    get currentTime() { return performance.now() / 1000; }
    get state() { return 'running'; }
    get sampleRate() { return 48000; }
    createOscillator() { return new EmptyNode(); }
    createGain() { return new EmptyNode(); }
    createBiquadFilter() { return new EmptyNode(); }
    createDynamicsCompressor() { return new EmptyNode(); }
    createStereoPanner() { return new EmptyNode(); }
    createDelay() { return new EmptyNode(); }
    // The spoken-cue scheduler needs duration, even for a silent visual check.
    // An immutable, zero-length sink discards all samples. No native audio buffer.
    createBuffer(channels, frames, rate) {
      if (channels !== 1 || rate !== 24000 || !Number.isSafeInteger(frames) || frames < 0)
        return deny();
      const sink = Object.freeze([]);
      return Object.freeze({duration: frames / rate, getChannelData: () => sink});
    }
    createBufferSource() { return new EmptyNode(); }
    decodeAudioData() { return deny(); }
    resume() { return Promise.resolve(); }
    suspend() { return Promise.resolve(); }
    close() { return Promise.resolve(); }
  }
  for (const key of ['AudioContext','webkitAudioContext','OfflineAudioContext',
                     'webkitOfflineAudioContext']) lock(window, key, EmptyContext);
  for (const key of ['Audio','AudioDecoder','AudioEncoder','AudioData','AudioBuffer','AudioWorklet',
                     'MediaSource','MediaRecorder','MediaStream','MediaStreamTrack',
                     'RTCPeerConnection','webkitRTCPeerConnection','Worker','SharedWorker',
                     'SpeechSynthesisUtterance']) lock(window, key, deny);
  lock(window, 'speechSynthesis', Object.freeze({speak: deny, cancel() {}}));
  lock(window, 'open', deny);
  if (navigator.mediaDevices) {
    for (const key of ['getUserMedia','getDisplayMedia','getUserMediaLegacy'])
      lock(navigator.mediaDevices, key, deny);
  }
  for (const key of ['getUserMedia','webkitGetUserMedia','requestMIDIAccess']) lock(navigator, key, deny);
  if (navigator.serviceWorker) lock(navigator.serviceWorker, 'register', deny);
  if (window.HTMLMediaElement) {
    const p = HTMLMediaElement.prototype;
    lock(p, 'play', deny);
    lock(p, 'load', deny);
    for (const key of ['src','srcObject','autoplay']) {
      Object.defineProperty(p, key, {get() { return key === 'autoplay' ? false : null; },
                                    set: deny, configurable: false});
    }
  }
  const create = Document.prototype.createElement;
  lock(Document.prototype, 'createElement', function(name, ...args) {
    if (['audio','video','source','object','embed','iframe','frame'].includes(String(name).toLowerCase())) return deny();
    return Reflect.apply(create, this, [name, ...args]);
  });
  const createNS = Document.prototype.createElementNS;
  lock(Document.prototype, 'createElementNS', function(ns, name, ...args) {
    if (['audio','video','source','object','embed','iframe','frame'].includes(String(name).toLowerCase())) return deny();
    return Reflect.apply(createNS, this, [ns, name, ...args]);
  });
})();"""

CSP = "media-src 'none'; worker-src 'none'; object-src 'none'; frame-src 'none'"


class NetworkGate:
    """Pin the first top-level navigation to the runner's loopback server."""

    def __init__(self):
        self.origin = None

    async def handle(self, route):
        req = route.request
        url = urlsplit(req.url)
        origin = (url.scheme, url.hostname, url.port)
        if self.origin is None:
            if not (req.is_navigation_request() and req.resource_type == 'document'
                    and req.frame.parent_frame is None and url.scheme == 'http'
                    and url.hostname == '127.0.0.1' and url.port):
                await route.abort()
                return
            self.origin = origin
        if origin != self.origin or req.resource_type == 'media':
            await route.abort()
            return
        if req.resource_type == 'document':
            if req.frame.parent_frame is not None:
                await route.abort()
                return
            response = await route.fetch(max_redirects=0)
            if 300 <= response.status < 400:
                await route.abort()
                return
            headers = dict(response.headers)
            previous = headers.get('content-security-policy')
            headers['content-security-policy'] = f'{previous}, {CSP}' if previous else CSP
            await route.fulfill(response=response, headers=headers)
        else:
            await route.continue_()


class SilentBrowser:
    def __init__(self, browser):
        self.browser = browser

    async def new_context(self, **kwargs):
        kwargs['service_workers'] = 'block'
        context = await self.browser.new_context(**kwargs)
        await context.add_init_script(script=SILENT_INIT)
        await context.route('**/*', NetworkGate().handle)
        if not hasattr(context, 'route_web_socket'):
            await context.close()
            raise RuntimeError('Playwright WebSocket interception is required')
        async def close_socket(socket):
            await socket.close()
        await context.route_web_socket('**/*', close_socket)
        if hasattr(context, "on"):
            def watch(page):
                errors = 0

                def notify_error(err):
                    nonlocal errors
                    errors += 1
                    if errors <= 3:
                        print("Page error:", getattr(err, "name", "unknown"),
                              "media blocked" if "Audio and media disabled" in str(err) else "unhandled", file=sys.stderr, flush=True)
                page.on("pageerror", notify_error)

            context.on("page", watch)
        return context

    async def close(self):
        await self.browser.close()


class SilentChromium:
    def __init__(self, chromium):
        self.chromium = chromium

    async def launch(self, **kwargs):
        kwargs['args'] = [*kwargs.get('args', []), '--disable-audio-output', '--disable-speech-api']
        return SilentBrowser(await self.chromium.launch(**kwargs))


@contextlib.asynccontextmanager
async def silent_playwright(factory):
    async with factory() as playwright:
        class Isolated:
            chromium = SilentChromium(playwright.chromium)
        yield Isolated()


def make_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game', choices=('chorus', 'duet'), required=True, help='B2 or E1 only')
    parser.add_argument('--url', default='ws://127.0.0.1:18790/v1/session')
    parser.add_argument('--output', type=Path, default=arena_run.ROOT / 'benchmarks/pikadive/results')
    parser.add_argument('--chromium')
    parser.add_argument('--interval', type=float, default=0.25)
    parser.add_argument('--timeout', type=float, default=600)
    parser.add_argument('--realtime', action='store_true')
    parser.add_argument('--check', action='store_true', help='Runner setup check without backend connection')
    parser.add_argument('--preflight', action='store_true', help='Validate arguments without starting a browser')
    return parser


def validate_args(args):
    url = urlsplit(args.url)
    if (url.scheme != 'ws' or url.hostname not in ('127.0.0.1', 'localhost')
            or url.path != '/v1/session' or url.username or url.password or url.query or url.fragment):
        raise ValueError('Use a loopback ws:// URL ending in /v1/session')
    if args.game not in ('chorus', 'duet'):
        raise ValueError('Only B2 and E1 are supported')
    if not math.isfinite(args.interval) or args.interval < 0.065:
        raise ValueError('--interval must be finite and at least 0.065')
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        raise ValueError('--timeout must be positive and finite')


async def run_diagnostic(args):
    from playwright.async_api import async_playwright

    validate_args(args)
    args.output = args.output / 'visual-diagnostic'
    args.output.mkdir(parents=True, exist_ok=True)
    manifest = args.output / 'README-visual-only.txt'
    manifest.write_text('Visual-only diagnostic. Audio disabled. Exports are NOT formal audio scores.\n',
                        encoding='utf-8')
    args.guard = False
    # The existing runner prints the public prompt and score. Keep these out of logs.
    with patch('playwright.async_api.async_playwright', lambda: silent_playwright(async_playwright)):
        with open(os.devnull, 'w', encoding='utf-8') as sink, contextlib.redirect_stdout(sink):
            await arena_run.run(args)
    print(f'Visual-only diagnostic complete. Audio scores are invalid. Output: {args.output}')


def main():
    parser = make_parser()
    args = parser.parse_args()
    try:
        validate_args(args)
    except ValueError as exc:
        parser.error(str(exc))
    if args.preflight:
        print('Preflight OK. Visual diagnostic only. No browser or service started.')
        return
    try:
        asyncio.run(run_diagnostic(args))
    except Exception:
        # Runner exceptions may contain page text. Avoid exposing it in logs.
        parser.exit(1, 'Visual diagnostic failed. No formal audio score is valid.\n')


if __name__ == '__main__':
    main()
