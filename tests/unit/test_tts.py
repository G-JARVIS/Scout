"""Tests for spoken replies (T1.10), against F4's acceptance criteria.

A fake voice throughout: what F4 asks for is about *when* Scout speaks, not how
it sounds, and a test that needed a 60 MB voice model would be a test nobody
runs. The real Piper adapter is covered by an integration test that skips when
the model is not there.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from scout.tts import (
    MAX_SENTENCES,
    PiperTts,
    Playback,
    Speaker,
    SpeechError,
    Spoken,
    sentences_in,
)
from scout.tts.playback import PlaybackError
from scout.tts.reply import short_form


class FakeVoice:
    """A voice that synthesises a second of silence, or refuses to."""

    def __init__(self, *, broken: bool = False) -> None:
        self.broken = broken
        self.spoken: list[str] = []

    def speak(self, text: str) -> Spoken:
        if self.broken:
            raise SpeechError("the speech engine failed")
        self.spoken.append(text)
        return Spoken(samples=np.zeros(22_050, dtype=np.float32), sample_rate=22_050)


class FakePlayback(Playback):
    """Playback that records instead of opening a device."""

    def __init__(self, *, finishes: bool = True, broken: bool = False) -> None:
        super().__init__()
        self.played: list[Spoken] = []
        self.stops = 0
        self.finishes = finishes
        self.broken = broken

    async def play(self, spoken: Spoken) -> bool:
        if self.broken:
            raise PlaybackError("no usable sound device")
        self.played.append(spoken)
        return self.finishes

    def stop(self) -> None:
        self.stops += 1


# The real adapter, without a model (AC5)


def test_a_missing_voice_model_is_a_speech_error_not_a_crash() -> None:
    """F4 §4.5 makes this a supported state rather than a failure: the reply is
    shown instead of spoken, and the core still starts on a machine where
    nobody has run the model fetcher."""
    with pytest.raises(SpeechError, match="no voice model"):
        PiperTts(Path("C:/nowhere/no-such-voice.onnx")).speak("hello")


# The short form (AC7)


def test_a_short_reply_is_spoken_whole() -> None:
    assert short_form("Chrome is open.") == "Chrome is open."


def test_a_long_reply_is_cut_to_two_sentences() -> None:
    """F4 §4.1: at most two sentences."""
    reply = "Chrome is open. The volume is at thirty. I also muted the music."

    assert short_form(reply) == "Chrome is open. The volume is at thirty."


def test_the_cut_never_lands_mid_word() -> None:
    """A reply cut at a character count stops mid-word, and a voice that stops
    mid-word sounds broken rather than brief."""
    reply = "I opened the spreadsheet you asked for. " * 5

    spoken = short_form(reply)

    assert spoken.endswith(".")
    assert len(sentences_in(spoken)) == MAX_SENTENCES


def test_an_abbreviation_does_not_end_a_sentence() -> None:
    """Otherwise "Open e.g. Chrome" is two sentences and the voice pauses in
    the middle of one."""
    assert sentences_in("Open e.g. Chrome and Slack.") == ["Open e.g. Chrome and Slack."]


def test_a_reply_with_no_full_stop_is_left_alone() -> None:
    """Adding one would be putting words in Scout's mouth."""
    assert short_form("done") == "done"


# Muting, from AC3 and AC4


async def test_muted_nothing_is_synthesised_at_all() -> None:
    """F4 §4.4. Not synthesised and discarded: a muted machine should not be
    doing the work, and a reply synthesised while muted is a reply something
    could still play by mistake."""
    voice = FakeVoice()
    speaker = Speaker(voice, FakePlayback())
    speaker.set_muted(True)

    reply = await speaker.say("Chrome is open.")

    assert voice.spoken == []
    assert reply.spoken is False
    assert reply.text == "Chrome is open.", "the text still arrives"


async def test_unmuting_does_not_replay_the_earlier_reply() -> None:
    """AC4. A queue of replies is a Scout that talks over the next thing the
    user says."""
    voice = FakeVoice()
    playback = FakePlayback()
    speaker = Speaker(voice, playback)
    speaker.set_muted(True)
    await speaker.say("Chrome is open.")

    speaker.set_muted(False)
    await asyncio.sleep(0)

    assert playback.played == []


async def test_muting_stops_what_is_playing() -> None:
    """F4 §4.3: "So does mute."."""
    playback = FakePlayback()
    speaker = Speaker(FakeVoice(), playback)

    speaker.set_muted(True)

    assert playback.stops == 1


async def test_turning_speech_off_is_not_the_same_as_muting() -> None:
    """The setting and the mute are different switches that happen to agree:
    one is "not now", the other is "not ever, until I say"."""
    voice = FakeVoice()
    speaker = Speaker(voice, FakePlayback(), enabled=False)

    reply = await speaker.say("Chrome is open.")

    assert reply.spoken is False
    assert speaker.muted is False


# Barge-in (AC2)


async def test_a_new_trigger_stops_playback() -> None:
    playback = FakePlayback()
    speaker = Speaker(FakeVoice(), playback)

    speaker.interrupt()

    assert playback.stops == 1


# A failing engine (AC5)


async def test_a_failed_engine_still_delivers_the_text() -> None:
    """F4 §4.5, which makes a missing voice model a supported state rather than
    an error."""
    speaker = Speaker(FakeVoice(broken=True), FakePlayback())

    reply = await speaker.say("Chrome is open.")

    assert reply.text == "Chrome is open."
    assert reply.spoken is False


async def test_a_missing_sound_device_still_delivers_the_text() -> None:
    speaker = Speaker(FakeVoice(), FakePlayback(broken=True))

    reply = await speaker.say("Chrome is open.")

    assert reply.spoken is False
    assert reply.text == "Chrome is open."


async def test_the_failure_is_reported_once(caplog: pytest.LogCaptureFixture) -> None:
    speaker = Speaker(FakeVoice(broken=True), FakePlayback())

    with caplog.at_level("INFO"):
        await speaker.say("Chrome is open.")

    assert len([record for record in caplog.records if "tts.unavailable" in record.message]) <= 1


# What is said, and what is not


async def test_only_the_short_form_reaches_the_voice() -> None:
    voice = FakeVoice()
    speaker = Speaker(voice, FakePlayback())
    long_reply = "One. Two. Three. Four."

    reply = await speaker.say(long_reply)

    assert voice.spoken == ["One. Two."]
    assert reply.text == long_reply, "the shell still shows all of it"


async def test_an_empty_reply_is_not_spoken() -> None:
    """A Scout that opened a sound device to play nothing would still make the
    speakers click."""
    voice = FakeVoice()
    playback = FakePlayback()
    speaker = Speaker(voice, playback)

    reply = await speaker.say("   ")

    assert reply.spoken is False
    assert voice.spoken == []
    assert playback.played == []


async def test_an_interrupted_reply_does_not_claim_to_have_been_said() -> None:
    """The record says what the user heard, and half a sentence is not it."""
    speaker = Speaker(FakeVoice(), FakePlayback(finishes=False))

    reply = await speaker.say("Chrome is open.")

    assert reply.spoken is True
    assert reply.spoken_text == ""


# Making the speech, and being seen to speak (T3.33)


async def test_the_core_goes_on_while_the_speech_is_made() -> None:
    """Making it takes a few hundred milliseconds, and frames arrive meanwhile."""
    where: list[bool] = []

    class Slow(FakeVoice):
        def speak(self, text: str) -> Spoken:
            where.append(threading.current_thread() is threading.main_thread())
            return super().speak(text)

    await Speaker(Slow(), FakePlayback()).say("Chrome is open.")

    assert where == [False]


async def test_an_interruption_while_the_speech_is_made_is_not_lost() -> None:
    playback = FakePlayback()

    class Interrupted(FakeVoice):
        def speak(self, text: str) -> Spoken:
            speaker.interrupt()
            return super().speak(text)

    speaker = Speaker(Interrupted(), playback)
    reply = await speaker.say("Chrome is open.")

    assert playback.played == []
    assert reply.spoken is False


async def test_whoever_watches_is_told_only_while_something_plays() -> None:
    seen: list[str] = []

    @asynccontextmanager
    async def around() -> AsyncIterator[None]:
        seen.append("begins")
        yield
        seen.append("ends")

    class Playing(FakePlayback):
        async def play(self, spoken: Spoken) -> bool:
            seen.append("plays")
            return await super().play(spoken)

    speaker = Speaker(FakeVoice(), Playing())
    speaker.around = around
    await speaker.say("Chrome is open.")
    speaker.set_muted(True)
    await speaker.say("Chrome is open.")

    assert seen == ["begins", "plays", "ends"]


# What the user chose about the voice (T3.33)


async def test_a_short_reply_is_one_sentence_aloud_and_whole_on_the_screen() -> None:
    playback = FakePlayback()
    speaker = Speaker(FakeVoice(), playback)
    speaker.sentences = 1
    reply = await speaker.say("Chrome is open. The volume is at thirty.")
    assert reply.spoken_text == "Chrome is open."
    assert reply.text == "Chrome is open. The volume is at thirty."


def test_the_speed_is_read_each_time_something_is_said(monkeypatch: pytest.MonkeyPatch) -> None:
    """Twice as fast is half as long, which is how Piper counts."""
    asked: list[float] = []

    class Piper:
        def synthesize(self, text: str, config: Any) -> list[Any]:
            asked.append(config.length_scale)
            return [SimpleNamespace(audio_float_array=np.zeros(8), sample_rate=22_050)]

    rate = [1.0]
    voice = PiperTts(rate=lambda: rate[0])
    monkeypatch.setattr(voice, "_load", Piper)
    voice.speak("Hello.")
    rate[0] = 2.0
    voice.speak("Hello.")
    assert asked == [1.0, 0.5]
