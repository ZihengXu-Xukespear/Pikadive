"""Pixel-only tests for real-time temporal frame selection."""
import io

import numpy as np
from PIL import Image

from skydive_agent.agent.motion import _motion_hint, select_motion_frames
from skydive_agent.types import ScreenFrame


def frame(pixels, ts, seq=0):
    buf = io.BytesIO()
    im = Image.fromarray(np.asarray(pixels, dtype=np.uint8))
    im.save(buf, format="PNG")
    return ScreenFrame(buf.getvalue(), im.width, im.height, seq=seq, ts=ts, mime_type="image/png")


def test_empty_single_and_invalid_inputs():
    assert select_motion_frames([]).frames == ()
    bad = ScreenFrame(b"bad image", 160, 90, ts=1)
    assert select_motion_frames([bad]).frames == (bad,)
    valid = frame(np.zeros((90, 160), dtype=np.uint8), .5)
    assert select_motion_frames([valid, bad]).frames == (bad,)


def test_static_views_do_not_add_image_tokens():
    data = np.zeros((90, 160), dtype=np.uint8)
    frames = [frame(data, t / 10, t) for t in range(5)]
    result = select_motion_frames(frames)
    assert result.frames == (frames[-1],)
    assert result.context == ""


def test_motion_keeps_temporal_views_and_original_latest():
    frames = []
    for i in range(6):
        data = np.zeros((90, 160), dtype=np.uint8)
        data[25:45, 12 + i * 12:28 + i * 12] = 220
        frames.append(frame(data, i * .1, i))
    result = select_motion_frames(frames, 3)
    assert len(result.frames) == 3
    assert result.frames[-1] is frames[-1]
    assert [f.seq for f in result.frames] == sorted(f.seq for f in result.frames)
    assert result.change_ratio > 0
    assert "current frame" in result.context
    assert select_motion_frames(frames, 1).frames == (frames[-1],)


def test_stale_views_are_not_used():
    data = np.zeros((90, 160), dtype=np.uint8)
    old = frame(data, 1)
    data[10:30, 10:30] = 255
    current = frame(data, 5)
    assert select_motion_frames([old, current]).frames == (current,)


def test_translation_hint_uses_scene_pixels():
    rng = np.random.default_rng(12)
    previous = rng.integers(0, 256, (90, 160), dtype=np.int16)
    current = np.roll(previous, shift=(1, 3), axis=(0, 1))
    assert _motion_hint(previous, current) == (3, 1)
    assert _motion_hint(previous, previous) is None
