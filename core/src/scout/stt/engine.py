"""Which engine transcribes, and what happens when it cannot (T1.6).

The choice is the user's, made in one setting, and Scout never makes it for
them: `stt_engine` is `local` until somebody changes it, because the local
engine is the one that keeps the user's voice on their own machine.

What this module adds beyond reading a setting is the answer to the question
the cloud raises: a provider that is unreachable must not lose the capture.
`with_local_fallback` hands a failed cloud request to the local engine, which
is slower than the user asked for and better than "I didn't catch that" for
something they said perfectly clearly. A failure that will not change — no key,
a rejected key — is not retried locally either, because the user would never
find out their key is wrong.
"""

from __future__ import annotations

from scout.audio.capture import CaptureResult
from scout.config import Settings
from scout.log import get_logger
from scout.stt.base import Transcriber, Transcript, TranscriptionError
from scout.stt.cloud import GroqWhisper
from scout.stt.whisper import FasterWhisper

__all__ = [
    "FallbackTranscriber",
    "transcribe_capture",
    "transcriber_for",
    "with_local_fallback",
]

log = get_logger(__name__)


async def transcribe_capture(
    capture: CaptureResult,
    transcriber: Transcriber,
    *,
    language: str | None = None,
) -> Transcript:
    """Transcribe a capture and destroy the audio, whatever happens.

    This exists so that discarding is structural rather than remembered
    (T1.7). "The pipeline calls `discard` when it is done" is a sentence that
    holds until the day someone returns early, raises, or adds a branch; a
    `finally` holds regardless. Any code that transcribes a capture goes
    through here.

    The transcript that comes back has the words in it — that is the point of
    transcribing — and those are stored in the encrypted database
    (`06-data-model.md`). The *audio* is what never outlives the turn.

    Args:
        capture: The capture to transcribe. Its audio is gone afterwards.
        transcriber: Whichever engine the user chose.
        language: An engine language code to force, or None to let it decide.
    """
    try:
        return await transcriber.transcribe(capture.audio, language=language)
    finally:
        capture.discard()


class FallbackTranscriber:
    """A cloud engine with the local one behind it.

    Args:
        primary: The engine the user chose.
        standby: What to try when the primary fails in a way that could be
            temporary.
    """

    def __init__(self, primary: Transcriber, standby: Transcriber) -> None:
        self._primary = primary
        self._standby = standby

    @property
    def name(self) -> str:
        return f"{self._primary.name} then {self._standby.name}"

    async def transcribe(
        self, audio: bytes | bytearray, *, language: str | None = None
    ) -> Transcript:
        try:
            return await self._primary.transcribe(audio, language=language)
        except TranscriptionError as error:
            if not error.retryable:
                # A missing or rejected key stays missing or rejected. Falling
                # back would hide it, and the user would go on believing they
                # are using the engine they paid for.
                raise
            log.warning(
                "stt.fell_back",
                primary=self._primary.name,
                standby=self._standby.name,
                reason=str(error),
            )
            return await self._standby.transcribe(audio, language=language)


def with_local_fallback(primary: Transcriber, settings: Settings) -> Transcriber:
    """Put the local engine behind `primary`, if the local engine is installed.

    A machine that has never run `fetch_models.py` has no local engine to fall
    back to, and failing to build one must not stop the engine the user asked
    for from working.
    """
    try:
        standby = FasterWhisper(size=settings.stt_model)
    except TranscriptionError as error:
        log.info("stt.no_fallback", reason=str(error))
        return primary
    return FallbackTranscriber(primary, standby)


def transcriber_for(settings: Settings) -> Transcriber:
    """Build the engine `settings.stt_engine` names.

    Raises:
        TranscriptionError: The local engine was chosen and its model is not
            installed. The cloud engine is built without contacting anything,
            so choosing it cannot fail here — it fails when it is used, which
            is where a network failure belongs.
    """
    if settings.stt_engine == "groq":
        log.info("stt.selected", engine="groq", language=settings.language, on_device=False)
        return with_local_fallback(GroqWhisper(), settings)

    transcriber = FasterWhisper(size=settings.stt_model)
    log.info("stt.selected", engine=transcriber.name, language=settings.language, on_device=True)
    return transcriber
