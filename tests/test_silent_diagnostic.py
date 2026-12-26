"""Offline-only tests. No game pages, services or native audio are started."""
import asyncio
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks' / 'pikadive'))
import silent_diagnostic as diagnostic


def test_only_visual_music_games_and_loopback_are_accepted():
    parser = diagnostic.make_parser()
    for game in ('chorus', 'duet'):
        diagnostic.validate_args(parser.parse_args(['--game', game]))
    with pytest.raises(SystemExit):
        parser.parse_args(['--game', 'desk'])
    for extra in (['--url', 'ws://example.org/v1/session'], ['--interval', 'nan'],
                  ['--timeout', 'inf'], ['--url', 'ws://localhost/v1/session?x=1']):
        with pytest.raises(ValueError):
            diagnostic.validate_args(parser.parse_args(['--game', 'chorus', *extra]))


def test_context_is_installed_before_page_and_requires_websocket_gate():
    events = []

    class Context:
        async def add_init_script(self, **kwargs):
            events.append(('init', kwargs['script']))

        async def route(self, pattern, handler):
            events.append(('route', pattern))

        async def route_web_socket(self, pattern, handler):
            events.append(('websocket', pattern))

        async def new_page(self):
            events.append(('page', None))

    context = Context()
    browser = SimpleNamespace(new_context=AsyncMock(return_value=context))

    async def check():
        isolated = await diagnostic.SilentBrowser(browser).new_context(viewport={'width': 1})
        await isolated.new_page()

    asyncio.run(check())
    assert [event[0] for event in events] == ['init', 'route', 'websocket', 'page']
    assert events[0][1] == diagnostic.SILENT_INIT
    assert browser.new_context.call_args.kwargs['service_workers'] == 'block'


def test_network_gate_blocks_media_external_frames_and_redirects():
    def request(url, kind='document', parent=None):
        return SimpleNamespace(url=url, resource_type=kind, frame=SimpleNamespace(parent_frame=parent),
                               is_navigation_request=lambda: kind == 'document')

    def route(req, status=200):
        response = SimpleNamespace(status=status, headers={})
        return SimpleNamespace(request=req, abort=AsyncMock(), continue_=AsyncMock(),
                               fetch=AsyncMock(return_value=response), fulfill=AsyncMock())

    async def check():
        gate = diagnostic.NetworkGate()
        first = route(request('http://127.0.0.1:1234/index.html'))
        await gate.handle(first)
        assert first.fulfill.await_args.kwargs['headers']['content-security-policy'] == diagnostic.CSP
        for req in (request('http://127.0.0.1:1234/file', 'media'),
                    request('http://127.0.0.1:9999/file', 'script'),
                    request('http://127.0.0.1:1234/frame', parent=object())):
            blocked = route(req)
            await gate.handle(blocked)
            blocked.abort.assert_awaited_once()
        redirect = route(request('http://127.0.0.1:1234/redirect'), 302)
        await gate.handle(redirect)
        redirect.abort.assert_awaited_once()
        redirect.fulfill.assert_not_awaited()
        script = route(request('http://127.0.0.1:1234/app.js', 'script'))
        await gate.handle(script)
        script.continue_.assert_awaited_once()

    asyncio.run(check())


@pytest.mark.skipif(not shutil.which('node'), reason='Node is unavailable')
def test_silent_shim_in_synthetic_javascript_environment():
    # No browser or native audio APIs exist in this VM. Only inert shells are exercised.
    harness = r'''
const vm = require('node:vm');
const fs = require('node:fs');
const assert = require('node:assert/strict');
class Document { createElement() { return {}; } createElementNS() { return {}; } }
class HTMLMediaElement { play() { throw Error('native play'); } }
const sandbox = {Document, HTMLMediaElement, navigator: {}, performance: {now: () => 1000}};
sandbox.window = sandbox;
for (const name of ['AudioContext','webkitAudioContext','Audio','AudioDecoder'])
  sandbox[name] = function() { throw Error('native audio reached'); };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(0, 'utf8'), sandbox);
const ctx = new sandbox.AudioContext();
assert.equal(ctx.currentTime, 1);
const node = ctx.createOscillator();
node.frequency.value = 123;
assert.equal(node.frequency.value, 0);
assert.equal(node.connect(ctx.destination), ctx.destination);
node.start(); node.stop();
assert.throws(() => ctx.decodeAudioData());
const timer = ctx.createBuffer(1, 12000, 24000);
assert.equal(timer.duration, 0.5);
assert.equal(timer.getChannelData(0).length, 0);
assert.ok(Object.isFrozen(timer.getChannelData(0)));
assert.throws(() => ctx.createBuffer(2, 12000, 48000));
assert.throws(() => ctx.createBuffer(1, -10, 24000));
const src = ctx.createBufferSource();
src.buffer = timer;
src.start();
src.stop();
assert.throws(() => new sandbox.Audio());
assert.throws(() => new HTMLMediaElement().play());
assert.throws(() => new Document().createElement('audio'));
assert.throws(() => new Document().createElementNS('', 'iframe'));
'''
    result = subprocess.run(['node', '-e', harness], input=diagnostic.SILENT_INIT,
                            text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr
