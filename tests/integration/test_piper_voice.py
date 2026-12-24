"""The real voice, when it is on the machine (T1.10).

Skipped when the model is not there, like the other model tests: CI has no
models, and a test that silently passed because a 63 MB file was missing would
be worse than one that says it did not run.
"""

from __future__ import annotations

import pytest

from scout.tts import PiperTts, SpeechError, default_voice_path

pytestmark = pytest.mark.skipif(
    not default_voice_path().is_file(),
    reason="no voice model; run scripts/fetch_models.py",
)


def test_a_reply_is_synthesised() -> None:
    spoken = PiperTts().speak("Chrome is open.")

    assert spoken.sample_rate == 22_050, "the medium voices synthesise at 22.05 kHz"
    assert spoken.seconds > 0.3, "a three-word sentence is not instantaneous"
    assert abs(float(spoken.samples.max())) <= 1.0, "float32 audio stays in range"


def test_the_voice_is_loaded_once() -> None:
    """F4 §10 gives first audio 300 ms, and the model cannot be read inside
    that: the first reply pays for it and the rest do not."""
    import time  # noqa: PLC0415 - only this test measures

    voice = PiperTts()
    voice.speak("Warming up.")

    started = time.perf_counter()
    voice.speak("Chrome is open.")
    elapsed_ms = (time.perf_counter() - started) * 1000

    assert elapsed_ms < 2000, f"synthesis took {elapsed_ms:.0f} ms after loading"


def test_an_empty_reply_is_refused() -> None:
    with pytest.raises(SpeechError):
        PiperTts().speak("   ")
