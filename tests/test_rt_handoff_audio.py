"""The consonant before a handback must survive VAD without starting speech by itself."""

import pytest

from skydive_agent.audio.vad import EnergyVAD, SileroVAD
from skydive_agent.config import VADConfig


@pytest.mark.parametrize("neural", [False, True])
@pytest.mark.parametrize("lead_ms", [0, 320])
def test_manual_handoff_preroll_is_bounded_and_does_not_trigger_detection(
    neural, lead_ms
):
    cfg = VADConfig(sample_rate=16000, start_ms=64, hangover_ms=96)
    loud = b"\x00\x20" * 512
    low = b"\x01\x00" * 512
    vad = (
        SileroVAD(cfg, prob_fn=lambda data: float(data == loud))
        if neural
        else EnergyVAD(cfg)
    )

    def feed(chunk):
        return vad.feed(chunk, lead_ms=lead_ms) if lead_ms else vad.feed(chunk)

    for _ in range(14):
        assert not feed(low)
    assert not feed(loud)
    first = feed(loud)[0]
    assert first.kind == "speech_start"
    expected = low * (lead_ms // 32) + loud * 2
    assert first.pcm == expected
    assert first.duration_ms == lead_ms + 64
    end = [ev for _ in range(3) for ev in feed(low) if ev.kind == "speech_end"]
    assert len(end) == 1
    assert end[0].pcm == expected + low * 3
    feed(low)
    vad.reset()
    assert not vad.feed(loud)
    assert vad.feed(loud)[0].pcm == loud * 2
