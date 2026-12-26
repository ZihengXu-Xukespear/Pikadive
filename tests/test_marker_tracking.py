"""Controlled moving-object fixtures. No assets, coordinates or answer keys from Arena."""

import io

import numpy as np
from PIL import Image
import pytest

from skydive_agent.agent.tracking import MarkerTracker, requests_tracking
from skydive_agent.types import ScreenFrame


def image(ts, positions, *, marked=False, channel=1, size=(640, 400)):
    scene = np.full((200, 320, 3), 27, dtype=np.uint8)
    for x, y in positions:
        scene[y - 10 : y + 10, x - 10 : x + 10, channel] = 208
    if marked:
        x, y = positions[0]
        scene[y + 11 : y + 19, x - 4 : x + 4] = 245
    out = io.BytesIO()
    Image.fromarray(scene).save(out, "JPEG", quality=90)
    return ScreenFrame(out.getvalue(), *size, ts=ts)


def row(channel):
    yield image(0, [(55, 89), (155, 100), (255, 100)], marked=True, channel=channel)
    for n in range(11):
        dy = min(12, n * 4, (10 - n) * 4)
        yield image(
            (n + 1) * 0.084,
            [(55 + 10 * n, 100 - dy), (155 - 10 * n, 100 + dy), (255, 100)],
            channel=channel,
        )


@pytest.mark.parametrize("channel", [0, 1, 2])
def test_tracks_identity_through_crossing(channel):
    tracker = MarkerTracker()
    frames = list(row(channel))
    assert not tracker.update(frames[:1], "pixel")
    assert "(310, 200)" in tracker.update(frames[1:], "pixel")
    assert "(484, 500)" in MarkerTracker().update(frames, "normalized")


def test_no_marker_means_no_hints_and_new_task_is_isolated():
    frames = list(row(0))
    assert MarkerTracker().update(frames, "pixel")
    assert not MarkerTracker().update(frames[1:], "pixel")
    assert not requests_tracking("Open the attached sheet")
    assert not requests_tracking("Keep track of changes")
    assert not requests_tracking("Track a package")
    assert not requests_tracking("Enable Track Changes")
    assert not requests_tracking("跟踪订单状态")
    assert requests_tracking("请追踪那个移动的图标")
    assert requests_tracking("Track the moving label")
    assert requests_tracking("跟踪先亮起的目标")


def test_no_stale_hints_or_guesses_on_dropout():
    tracker = MarkerTracker()
    assert tracker.update(list(row(2)), "pixel")
    assert not tracker.update([], "pixel")
    assert not tracker.update([image(1, [(55, 100), (255, 100)], channel=2)], "pixel")
    assert not tracker.update([image(2, [(55, 100), (255, 100)], channel=2)], "pixel")
    assert not tracker.update(
        [image(2.1, [(55, 100), (155, 100), (255, 100)], channel=2)], "pixel"
    )


def test_merged_detection_is_not_a_measurement_and_recovers():
    tracker = MarkerTracker()
    frames = list(row(1))
    assert tracker.update(frames[:6], "pixel")
    assert not tracker.update([image(0.50, [(105, 100), (255, 100)])], "pixel")
    assert "(310, 200)" in tracker.update(frames[7:], "pixel")


def test_scene_switch_or_decode_failure_clears_identity():
    for bad in [
        image(1.0, [(55, 100), (155, 100), (255, 100)], size=(800, 600)),
        ScreenFrame(b"invalid", 640, 400, ts=1.0),
    ]:
        tracker = MarkerTracker()
        assert tracker.update(list(row(1)), "pixel")
        assert not tracker.update([bad], "pixel")
        assert not tracker.update(
            [image(1.1, [(55, 100), (155, 100), (255, 100)])], "pixel"
        )
