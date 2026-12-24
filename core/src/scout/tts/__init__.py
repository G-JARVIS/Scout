"""Spoken replies (F4): the voice, the playback, and the rules about both."""

from __future__ import annotations

from scout.tts.playback import BLOCK_FRAMES, Playback, PlaybackError
from scout.tts.reply import MAX_SENTENCES, sentences_in, short_form
from scout.tts.speaker import Reply, Speaker
from scout.tts.voice import (
    DEFAULT_VOICE,
    SAMPLE_RATE,
    PiperTts,
    SpeechError,
    Spoken,
    Voice,
    default_voice_path,
)

__all__ = [
    "BLOCK_FRAMES",
    "DEFAULT_VOICE",
    "MAX_SENTENCES",
    "SAMPLE_RATE",
    "PiperTts",
    "Playback",
    "PlaybackError",
    "Reply",
    "Speaker",
    "SpeechError",
    "Spoken",
    "Voice",
    "default_voice_path",
    "sentences_in",
    "short_form",
]
