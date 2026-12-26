"""Transient, coarse descriptions of a live mono PCM stream.

Input is 24 kHz signed little-endian PCM16, as delivered by arena_audio's
callback. No audio is written or returned. Only the latest coarse acoustic
description is retained. This is not speech recognition or a note decoder.
"""

from __future__ import annotations

import numpy as np

SAMPLE_RATE = 24_000
FRAME_SAMPLES = 480
FRAME_BYTES = FRAME_SAMPLES * 2


class LiveAudio:
    """Consume small PCM packets and expose the most recent acoustic state."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._pending = b""
        self._previous_db = -90.0
        self._since_onset = SAMPLE_RATE
        self._description = "No audio received."

    def feed(self, pcm: bytes) -> None:
        """Accept arbitrary packet lengths. Call from one serialized callback."""
        if len(pcm) % 2:
            raise ValueError("PCM16 packets must contain whole samples")
        data = self._pending + pcm
        end = len(data) - len(data) % FRAME_BYTES
        onset = False
        for offset in range(0, end, FRAME_BYTES):
            frame = (
                np.frombuffer(
                    data, dtype="<i2", count=FRAME_SAMPLES, offset=offset
                ).astype(np.float64)
                / 32768.0
            )
            rms = float(np.sqrt(np.mean(frame * frame)))
            db = 20.0 * np.log10(max(rms, 1e-5))
            self._since_onset += FRAME_SAMPLES
            if (
                db > -50
                and db - self._previous_db >= 7
                and self._since_onset >= SAMPLE_RATE * 0.08
            ):
                onset = True
                self._since_onset = 0
            self._previous_db = db
            if db <= -50:
                self._description = "Audio is quiet."
                continue
            volume = "soft" if db < -32 else "moderate" if db < -16 else "loud"
            # Broad spectral brightness only. No pitch, note or melody output.
            spectrum = np.abs(np.fft.rfft(frame * np.hanning(FRAME_SAMPLES)))
            frequencies = np.fft.rfftfreq(FRAME_SAMPLES, 1 / SAMPLE_RATE)
            centroid = float(
                np.dot(spectrum, frequencies) / max(float(spectrum.sum()), 1e-12)
            )
            brightness = (
                "low-frequency"
                if centroid < 600
                else "mid-frequency"
                if centroid < 2200
                else "high-frequency"
            )
            self._description = f"Audio is {volume} with {brightness} energy."
        self._pending = data[end:]
        if onset:
            self._description += " A sound onset was detected in the latest packet."

    def describe(self) -> str:
        """Return the latest description without exposing samples or a history."""
        return self._description


class RepetitionMeter:
    """Report aggregate spectral repetition without an event sequence.

    References are broad-band energy summaries in memory. The public result
    is a running aggregate and never includes event identities or timings.
    """

    _BAND_EDGES = np.array([0, 180, 400, 850, 1800, 3800, 8000, 12001])

    def __init__(self, reference_count: int = 5) -> None:
        if not 1 <= reference_count <= 32:
            raise ValueError("reference_count must be between 1 and 32")
        self.reference_count = reference_count
        self.reset()

    def reset(self) -> None:
        self._pending = b""
        self._previous_db = -90.0
        self._since_onset = SAMPLE_RATE
        self._references: list[np.ndarray] = []
        self._mean: float | None = None

    def feed(self, pcm: bytes) -> None:
        """Consume serialized PCM16 packets, keeping only coarse summaries."""
        if len(pcm) % 2:
            raise ValueError("PCM16 packets must contain whole samples")
        data = self._pending + pcm
        end = len(data) - len(data) % FRAME_BYTES
        for offset in range(0, end, FRAME_BYTES):
            frame = (
                np.frombuffer(
                    data, dtype="<i2", count=FRAME_SAMPLES, offset=offset
                ).astype(np.float64)
                / 32768.0
            )
            rms = float(np.sqrt(np.mean(frame * frame)))
            db = 20 * np.log10(max(rms, 1e-5))
            self._since_onset += FRAME_SAMPLES
            onset = (
                db > -50
                and db - self._previous_db >= 7
                and self._since_onset >= SAMPLE_RATE * 0.08
            )
            self._previous_db = db
            if not onset:
                continue
            self._since_onset = 0
            power = np.abs(np.fft.rfft(frame * np.hanning(FRAME_SAMPLES))) ** 2
            frequencies = np.fft.rfftfreq(FRAME_SAMPLES, 1 / SAMPLE_RATE)
            bands = np.histogram(frequencies, bins=self._BAND_EDGES, weights=power)[0]
            signature = bands / max(float(np.linalg.norm(bands)), 1e-12)
            if len(self._references) < self.reference_count:
                self._references.append(signature)
            else:
                similarity = max(
                    float(np.dot(signature, ref)) for ref in self._references
                )
                similarity = min(1.0, max(0.0, similarity))
                self._mean = (
                    similarity
                    if self._mean is None
                    else 0.8 * self._mean + 0.2 * similarity
                )
        self._pending = data[end:]

    def repetition(self) -> float | None:
        """Return the smoothed aggregate similarity, or None during warm-up."""
        return self._mean
