"""Tests use isolated synthetic tones and silence, without audio files."""

import numpy as np
import pytest
from live_audio import FRAME_SAMPLES, SAMPLE_RATE, LiveAudio, RepetitionMeter


def tone(frequency: float, amplitude: float, frames: int = 1) -> bytes:
    t = np.arange(FRAME_SAMPLES * frames) / SAMPLE_RATE
    return (
        (np.sin(2 * np.pi * frequency * t) * amplitude * 32767).astype("<i2").tobytes()
    )


def test_silence_onset_and_reset():
    listener = LiveAudio()
    assert listener.describe() == "No audio received."
    listener.feed(bytes(FRAME_SAMPLES * 2))
    assert listener.describe() == "Audio is quiet."
    listener.feed(tone(400, 0.2))
    assert "moderate" in listener.describe()
    assert "low-frequency" in listener.describe()
    assert "onset" in listener.describe()
    listener.feed(tone(400, 0.2))
    assert "onset" not in listener.describe()
    listener.reset()
    assert listener.describe() == "No audio received."


def test_packets_may_split_frames():
    data = tone(4000, 0.5)
    listener = LiveAudio()
    listener.feed(data[:100])
    assert listener.describe() == "No audio received."
    listener.feed(data[100:])
    assert "high-frequency" in listener.describe()
    assert "loud" in listener.describe()


def test_invalid_pcm_is_rejected_without_changing_state():
    listener = LiveAudio()
    with pytest.raises(ValueError):
        listener.feed(b"\x00")
    assert listener.describe() == "No audio received."


def test_repetition_aggregate_and_reset():
    meter = RepetitionMeter(reference_count=2)
    quiet = bytes(FRAME_SAMPLES * 2 * 5)
    for frequency in (400, 400):
        meter.feed(tone(frequency, 0.2))
        meter.feed(quiet)
    assert meter.repetition() is None
    meter.feed(tone(400, 0.2))
    repeated = meter.repetition()
    assert repeated is not None and repeated > 0.99
    meter.feed(quiet)
    meter.feed(tone(6000, 0.2))
    changed = meter.repetition()
    assert changed is not None and changed < repeated
    meter.reset()
    assert meter.repetition() is None


def test_repetition_packet_boundaries_and_validation():
    with pytest.raises(ValueError):
        RepetitionMeter(0)
    meter = RepetitionMeter(1)
    data = tone(400, 0.2)
    meter.feed(data[:10])
    meter.feed(data[10:])
    with pytest.raises(ValueError):
        meter.feed(b"x")
    assert meter.repetition() is None
    meter.feed(bytes(FRAME_SAMPLES * 2 * 5))
    meter.feed(data)
    assert meter.repetition() is not None
