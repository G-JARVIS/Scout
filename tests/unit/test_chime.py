"""The two sounds Scout makes that are not speech (08-design-system.md §6)."""

from __future__ import annotations

import numpy as np
import pytest

from scout.audio import FORMAT
from scout.audio.vad import SileroVad, default_model_path
from scout.tts.chime import DONE, WAKE, Chimes, chime
from scout.tts.playback import Playback, PlaybackError
from scout.tts.voice import Spoken


class Heard(Playback):
    def __init__(self, *, broken: bool = False) -> None:
        super().__init__()
        self.played: list[Spoken] = []
        self.broken = broken

    async def play(self, spoken: Spoken) -> bool:
        if self.broken:
            raise PlaybackError("no usable sound device")
        self.played.append(spoken)
        return True


@pytest.mark.parametrize("name", [WAKE, DONE])
def test_a_chime_is_short_and_quiet_and_does_not_click(name: str) -> None:
    made = chime(name)
    assert made.seconds <= 0.3
    assert float(np.abs(made.samples).max()) <= 0.12
    # A sound that begins or ends away from zero is heard as a click.
    assert abs(float(made.samples[0])) < 0.001
    assert abs(float(made.samples[-1])) < 0.001


def test_the_two_can_be_told_apart() -> None:
    assert not np.array_equal(chime(WAKE).samples, chime(DONE).samples)


async def test_each_is_played_once_and_nothing_is_played_when_it_is_not_wanted() -> None:
    heard = Heard()
    wanted = {WAKE}
    chimes = Chimes(wanted.__contains__, heard)
    await chimes.play(WAKE)
    await chimes.play(DONE)
    assert len(heard.played) == 1


async def test_a_computer_without_speakers_is_not_a_problem() -> None:
    await Chimes(lambda _name: True, Heard(broken=True)).play(DONE)


@pytest.mark.skipif(
    not default_model_path().is_file(),
    reason="the voice activity model is not installed; run python scripts/fetch_models.py",
)
@pytest.mark.parametrize("name", [WAKE, DONE])
@pytest.mark.parametrize("gain", [1.0, 0.3, 0.05])
def test_the_recording_does_not_take_a_chime_for_speech(name: str, gain: float) -> None:
    """At its worst, the microphone hears it as loudly as it was played.

    Taken for speech, it would start the timer that ends the recording, and cut
    off somebody who takes a breath before talking.
    """
    made = chime(name, sample_rate=FORMAT.sample_rate)
    audio = (made.samples * gain * 32767).astype("<i2").tobytes()
    size = FORMAT.frame_bytes
    frames = [audio[at : at + size].ljust(size, b"\0") for at in range(0, len(audio), size)]
    vad = SileroVad()
    assert not any(vad.is_speech(frame) for frame in [*frames, *[FORMAT.silence()] * 10])
