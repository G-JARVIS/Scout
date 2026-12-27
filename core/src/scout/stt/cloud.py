"""Groq Whisper, off the device, when the user asks for it (T1.6).

`02-architecture.md` names Groq Whisper as the opt-in alternative to the local
engine, and T1.5 measured why someone would want it: `base` int8 costs about
3.1 s for any command on a mid-range laptop against a 500-900 ms budget.

Everything here is shaped by one fact: **this sends the user's voice to a
company.** So:

- It is never the default. `settings.stt_engine` is `local` until the user
  changes it, and nothing in Scout changes it for them.
- Silence never leaves the machine. An empty capture is answered locally, which
  also happens to be free and instant.
- The key is read from Credential Manager at the moment it is used and is never
  stored on the object, logged, or put in a URL
  (`04-security-privacy.md` §6).
- Every request is logged at INFO with the host and the number of bytes, so
  "the user sees which provider receives their text" is something the log can
  answer afterwards, not only a sentence in a settings screen.

What this module does not do is decide *whether* to use the cloud. That is
`engine.py`, reading a setting the user set.
"""

from __future__ import annotations

import io
import time
import wave
from typing import Any, Final

import httpx

from scout.audio.capture import zero_bytes
from scout.audio.format import BYTES_PER_SAMPLE, FORMAT, AudioFormat
from scout.config.secrets import SecretNotFoundError, read_secret, secret_ref_for
from scout.log import get_logger
from scout.stt.base import (
    Segment,
    Transcript,
    TranscriptionError,
    confidence_of,
    language_of,
)

__all__ = [
    "GROQ_ENDPOINT",
    "GROQ_MODEL",
    "GROQ_SECRET_REF",
    "GroqWhisper",
    "wav_bytes",
]

log = get_logger(__name__)

GROQ_ENDPOINT: Final = "https://api.groq.com/openai/v1/audio/transcriptions"
GROQ_MODEL: Final = "whisper-large-v3-turbo"
"""Groq's fast Whisper. Larger and more accurate than the local `base`, which
is the other half of why someone opts in."""

GROQ_SECRET_REF: Final = secret_ref_for("provider", "groq")
TIMEOUT_SECONDS: Final = 10.0
"""Past this, waiting costs more than the local engine would have."""

MAX_BYTES: Final = 25 * 1024 * 1024
"""Groq's upload limit. A 30 s capture is about 1 MB, so this is a guard
against a bug rather than a real constraint."""

#: Status codes worth trying again. 429 is a rate limit, the 5xx range is
#: Groq having a bad minute; 401 and 400 will fail again the same way.
RETRYABLE_STATUS: Final = frozenset({408, 429, 500, 502, 503, 504})


def wav_bytes(audio: bytes | bytearray, audio_format: AudioFormat = FORMAT) -> bytearray:
    """Wrap raw PCM in a WAV container.

    The capture path carries bare samples; the API wants a file it can
    recognise. A 44-byte header is cheaper than another dependency, and keeps
    the audio in memory where `04-security-privacy.md` requires it: writing a
    temporary file would put the user's voice on disk for the first time.
    """
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as container:
        container.setnchannels(audio_format.channels)
        container.setsampwidth(BYTES_PER_SAMPLE)
        container.setframerate(audio_format.sample_rate)
        container.writeframes(audio)
    # A bytearray so the caller can overwrite it once the request is done: this
    # is a second complete copy of the user's voice (T1.7).
    return bytearray(buffer.getvalue())


class GroqWhisper:
    """Transcription by Groq, for a user who turned it on.

    Args:
        client: An HTTP client to use instead of making one, which is how the
            tests reach this code without a network.
        model: The Whisper model to ask for.
        audio_format: Must match the capture format.
    """

    def __init__(
        self,
        *,
        client: httpx.AsyncClient | None = None,
        model: str = GROQ_MODEL,
        audio_format: AudioFormat = FORMAT,
    ) -> None:
        self._client = client
        self._model = model
        self._format = audio_format

    @property
    def name(self) -> str:
        return f"groq ({self._model})"

    async def transcribe(
        self, audio: bytes | bytearray, *, language: str | None = None
    ) -> Transcript:
        """Send one capture to Groq and return what it heard.

        Raises:
            TranscriptionError: No key, the key was rejected, the upload was
                refused, or Groq could not be reached. `retryable` says whether
                asking again is worth anything.
        """
        started = time.perf_counter()
        if not audio.strip(b"\x00"):
            # Silence does not leave the machine: there is nothing in it to
            # transcribe, and sending it would be a privacy cost for no gain.
            return Transcript(
                text="",
                language="en-IN",
                confidence=0.0,
                stt_ms=(time.perf_counter() - started) * 1000,
                model=self.name,
            )

        payload = wav_bytes(audio, self._format)
        if len(payload) > MAX_BYTES:
            raise TranscriptionError(
                f"the capture is {len(payload) // 1024} KB, more than the provider accepts",
                code="internal",
            )

        try:
            body = await self._post(payload, language)
        finally:
            # The container was a copy of the recording. Whatever the request
            # did, Scout does not keep it a moment longer than the call.
            zero_bytes(payload)
            payload.clear()
        segments = [
            Segment(
                text=str(segment.get("text", "")),
                start=float(segment.get("start", 0.0)),
                end=float(segment.get("end", 0.0)),
                avg_logprob=float(segment.get("avg_logprob", 0.0)),
                no_speech_prob=float(segment.get("no_speech_prob", 0.0)),
            )
            for segment in body.get("segments", [])
        ]
        text = str(body.get("text", "")).strip()

        transcript = Transcript(
            text=text,
            language=language_of(str(body.get("language", "")), text),
            # Groq returns the same per-segment figures Whisper produces
            # locally, so the confidence means the same thing here. With no
            # segments — which happens on short audio — there is nothing to
            # compute it from, and claiming a number would be inventing one.
            confidence=confidence_of(segments) if segments else 0.0,
            stt_ms=(time.perf_counter() - started) * 1000,
            model=self.name,
        )
        log.info("stt.finished", **transcript.as_log_fields())
        log.debug("stt.transcript", text=transcript.text)
        return transcript

    async def _post(self, payload: bytearray, language: str | None) -> dict[str, Any]:
        key = self._key()
        data: dict[str, str] = {
            "model": self._model,
            # The per-segment figures the confidence is computed from come only
            # with the verbose form.
            "response_format": "verbose_json",
        }
        if language in {"en", "hi"}:
            # Not for Hinglish: there is no hint here to keep its words from being
            # turned into English ones, and Groq is fast without being told.
            data["language"] = language

        # The host and the size, never the audio and never the key.
        log.info(
            "stt.cloud_request",
            host=httpx.URL(GROQ_ENDPOINT).host,
            bytes=len(payload),
            model=self._model,
        )

        try:
            response = await self._send(key, payload, data)
        except httpx.TimeoutException as exc:
            raise TranscriptionError(
                "the transcription provider did not answer in time",
                code="provider_unavailable",
                retryable=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise TranscriptionError(
                "the transcription provider could not be reached",
                code="provider_unavailable",
                retryable=True,
            ) from exc

        if response.status_code == httpx.codes.UNAUTHORIZED:
            raise TranscriptionError(
                "the transcription provider rejected the stored key; replace it in "
                "Credential Manager under Scout",
                code="provider_unavailable",
            )
        if response.status_code != httpx.codes.OK:
            raise TranscriptionError(
                f"the transcription provider answered {response.status_code}",
                code="provider_unavailable",
                retryable=response.status_code in RETRYABLE_STATUS,
            )

        try:
            body: dict[str, Any] = response.json()
        except ValueError as exc:
            raise TranscriptionError(
                "the transcription provider sent something that is not a transcript",
                code="provider_unavailable",
                retryable=True,
            ) from exc
        return body

    async def _send(self, key: str, payload: bytearray, data: dict[str, str]) -> httpx.Response:
        # Authorization header, not a query parameter: a URL ends up in logs,
        # proxies and error messages, and a key must not.
        headers = {"Authorization": f"Bearer {key}"}
        files = {"file": ("capture.wav", bytes(payload), "audio/wav")}

        if self._client is not None:
            return await self._client.post(GROQ_ENDPOINT, headers=headers, files=files, data=data)
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            return await client.post(GROQ_ENDPOINT, headers=headers, files=files, data=data)

    def _key(self) -> str:
        """Read the key at the moment of use, and never keep it.

        An object that holds a key is an object that can put one in a repr, a
        pickle or a crash dump.
        """
        try:
            return read_secret(GROQ_SECRET_REF)
        except SecretNotFoundError as exc:
            raise TranscriptionError(
                "no key is stored for the transcription provider; add one under "
                f"Scout / {GROQ_SECRET_REF} in Credential Manager",
                code="provider_unavailable",
            ) from exc
