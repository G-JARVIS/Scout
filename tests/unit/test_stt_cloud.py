"""Tests for cloud transcription and the choice between engines (T1.6).

Nothing here touches the network: every request goes to an `httpx.MockTransport`
that records what was sent and answers with what the tests decide. That is not
only for speed — a test suite that can reach Groq is a test suite that can leak
a developer's key and bill them for a run.

What matters most in this file is what the requests contain: the key in a
header and nowhere else, the audio in a container rather than on disk, and
silence that never leaves the machine at all.
"""

from __future__ import annotations

import io
import logging
import wave
from pathlib import Path
from typing import Any

import httpx
import pytest

from scout.audio.format import BYTES_PER_SAMPLE, FORMAT
from scout.config import Settings
from scout.config.secrets import SecretNotFoundError
from scout.log import configure_logging, get_logger
from scout.stt import (
    GROQ_ENDPOINT,
    GROQ_MODEL,
    GROQ_SECRET_REF,
    FallbackTranscriber,
    GroqWhisper,
    Transcriber,
    Transcript,
    TranscriptionError,
    transcriber_for,
    wav_bytes,
    with_local_fallback,
)

# Shaped like a real Groq key — gsk_ and 48 characters — because that shape is
# what `scout.log` redacts. A fake of another shape would make the test that
# reads the log file pass for the wrong reason.
KEY = "gsk_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0U1v2W3x4"
SPEECH = b"\x01\x02" * 16_000  # a second of something that is not silence
SILENCE = b"\x00\x00" * 16_000


def verbose_json(text: str = "open chrome", language: str = "en") -> dict[str, Any]:
    """A reply shaped like Groq's `verbose_json`."""
    return {
        "text": text,
        "language": language,
        "duration": 1.0,
        "segments": [
            {
                "id": 0,
                "start": 0.0,
                "end": 1.0,
                "text": text,
                "avg_logprob": -0.15,
                "no_speech_prob": 0.01,
            }
        ],
    }


class Recorder:
    """A transport that answers from a script and keeps every request."""

    def __init__(self, *responses: httpx.Response) -> None:
        self.requests: list[httpx.Request] = []
        self._responses = list(responses) or [httpx.Response(200, json=verbose_json())]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if len(self._responses) > 1:
            return self._responses.pop(0)
        return self._responses[0]

    @property
    def last(self) -> httpx.Request:
        assert self.requests, "nothing was sent"
        return self.requests[-1]

    @property
    def body(self) -> str:
        return self.last.content.decode("utf-8", errors="replace")


@pytest.fixture(autouse=True)
def stored_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """A key in the credential store, without touching the real one."""
    monkeypatch.setattr("scout.stt.cloud.read_secret", lambda _ref: KEY)


def groq(recorder: Recorder, **kwargs: Any) -> GroqWhisper:
    client = httpx.AsyncClient(transport=httpx.MockTransport(recorder))
    return GroqWhisper(client=client, **kwargs)


# The audio container


def test_the_capture_is_wrapped_in_a_wav_container() -> None:
    """The API wants a file it can recognise, and the capture path carries bare
    samples. 44 bytes of header rather than another dependency."""
    wrapped = wav_bytes(SPEECH)

    with wave.open(io.BytesIO(wrapped), "rb") as container:
        assert container.getframerate() == FORMAT.sample_rate
        assert container.getnchannels() == FORMAT.channels
        assert container.getsampwidth() == BYTES_PER_SAMPLE
        assert container.readframes(container.getnframes()) == SPEECH


def test_wrapping_keeps_the_audio_in_memory(tmp_path: Path) -> None:
    """No temporary file: `04-security-privacy.md` keeps audio in memory, and a
    temporary WAV would put the user's voice on disk for the first time."""
    before = set(tmp_path.iterdir())

    wav_bytes(SPEECH)

    assert set(tmp_path.iterdir()) == before


# What gets sent


async def test_the_request_goes_to_groq_with_the_model_and_verbose_json() -> None:
    recorder = Recorder()

    await groq(recorder).transcribe(SPEECH)

    assert str(recorder.last.url) == GROQ_ENDPOINT
    assert recorder.last.method == "POST"
    assert GROQ_MODEL in recorder.body
    assert "verbose_json" in recorder.body, "the confidence needs the per-segment figures"


async def test_the_key_travels_in_a_header_and_nowhere_else() -> None:
    recorder = Recorder()

    await groq(recorder).transcribe(SPEECH)

    assert recorder.last.headers["authorization"] == f"Bearer {KEY}"
    assert KEY not in str(recorder.last.url), "a key in a URL ends up in logs and proxies"
    assert KEY not in recorder.body


async def test_a_language_is_passed_on_when_one_is_forced() -> None:
    recorder = Recorder()

    await groq(recorder).transcribe(SPEECH, language="hi")

    assert 'name="language"' in recorder.body
    assert "hi" in recorder.body


async def test_no_language_is_sent_when_the_choice_is_open() -> None:
    """Hinglish needs the provider to decide, as it does locally."""
    recorder = Recorder()

    await groq(recorder).transcribe(SPEECH)

    assert 'name="language"' not in recorder.body


async def test_silence_never_leaves_the_machine() -> None:
    """Nothing in it to transcribe, and sending it would be a privacy cost for
    no gain at all."""
    recorder = Recorder()

    transcript = await groq(recorder).transcribe(SILENCE)

    assert recorder.requests == [], "silence was uploaded to a provider"
    assert transcript.is_empty


# What comes back


async def test_a_reply_becomes_a_transcript() -> None:
    recorder = Recorder(httpx.Response(200, json=verbose_json("chrome kholo", "hi")))

    transcript = await groq(recorder).transcribe(SPEECH)

    assert transcript.text == "chrome kholo"
    assert transcript.language == "hinglish"
    assert 0.0 < transcript.confidence < 1.0
    assert transcript.stt_ms > 0
    assert "groq" in transcript.model


async def test_a_reply_without_segments_claims_no_confidence() -> None:
    """Short audio comes back without the per-segment figures. A number would
    have to be invented, and an invented confidence is worse than none."""
    recorder = Recorder(httpx.Response(200, json={"text": "yes", "language": "en"}))

    transcript = await groq(recorder).transcribe(SPEECH)

    assert transcript.text == "yes"
    assert transcript.confidence == 0.0


async def test_an_empty_reply_is_an_empty_transcript() -> None:
    recorder = Recorder(httpx.Response(200, json={"text": "", "language": "en"}))

    assert (await groq(recorder).transcribe(SPEECH)).is_empty


# When it goes wrong


async def test_a_rejected_key_says_so_and_is_not_retryable() -> None:
    recorder = Recorder(httpx.Response(401, json={"error": {"message": "invalid api key"}}))

    with pytest.raises(TranscriptionError) as error:
        await groq(recorder).transcribe(SPEECH)

    assert "Credential Manager" in str(error.value)
    assert not error.value.retryable, "the same key will be rejected again"
    assert error.value.code == "provider_unavailable"


async def test_a_rate_limit_is_retryable() -> None:
    recorder = Recorder(httpx.Response(429, json={"error": "slow down"}))

    with pytest.raises(TranscriptionError) as error:
        await groq(recorder).transcribe(SPEECH)

    assert error.value.retryable


async def test_a_server_error_is_retryable() -> None:
    recorder = Recorder(httpx.Response(503, text="unavailable"))

    with pytest.raises(TranscriptionError) as error:
        await groq(recorder).transcribe(SPEECH)

    assert error.value.retryable


async def test_a_bad_request_is_not_retryable() -> None:
    recorder = Recorder(httpx.Response(400, json={"error": "unsupported"}))

    with pytest.raises(TranscriptionError) as error:
        await groq(recorder).transcribe(SPEECH)

    assert not error.value.retryable


async def test_a_timeout_is_reported_as_the_provider_not_answering() -> None:
    def time_out(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("too slow", request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(time_out))

    with pytest.raises(TranscriptionError, match="in time") as error:
        await GroqWhisper(client=client).transcribe(SPEECH)

    assert error.value.retryable


async def test_a_reply_that_is_not_json_is_reported_not_crashed() -> None:
    recorder = Recorder(httpx.Response(200, text="<html>maintenance</html>"))

    with pytest.raises(TranscriptionError, match="not a transcript"):
        await groq(recorder).transcribe(SPEECH)


async def test_a_missing_key_names_where_to_put_one(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(ref: str) -> str:
        raise SecretNotFoundError(ref)

    monkeypatch.setattr("scout.stt.cloud.read_secret", missing)
    recorder = Recorder()

    with pytest.raises(TranscriptionError) as error:
        await groq(recorder).transcribe(SPEECH)

    assert GROQ_SECRET_REF in str(error.value)
    assert recorder.requests == [], "a request was attempted without a key"


# The key stays out of the logs


async def test_the_key_never_reaches_a_log_file(tmp_path: Path) -> None:
    """`04-security-privacy.md` §6: logs never contain API keys. Written through
    the real logging chain and read back, because a recorder-based test would
    pass whatever the masking rules say."""
    configure_logging(logging.DEBUG, log_dir=tmp_path / "logs", force=True)
    recorder = Recorder()

    await groq(recorder).transcribe(SPEECH)
    get_logger("test.cloud").debug("stt.probe", note=f"the key is {KEY}")

    handlers = logging.getLogger().handlers
    logging.getLogger().handlers = []
    for handler in handlers:
        handler.flush()
        handler.close()
    written = (tmp_path / "logs" / "scout.log").read_text(encoding="utf-8")

    assert "stt.cloud_request" in written, "the request itself should be logged"
    assert "api.groq.com" in written, "the user must be able to see which provider got the audio"
    assert KEY not in written, "the key reached the log file"


async def test_the_request_log_says_who_got_what_without_the_audio(tmp_path: Path) -> None:
    configure_logging(logging.INFO, log_dir=tmp_path / "logs", force=True)
    recorder = Recorder()

    await groq(recorder).transcribe(SPEECH)

    handlers = logging.getLogger().handlers
    logging.getLogger().handlers = []
    for handler in handlers:
        handler.flush()
        handler.close()
    written = (tmp_path / "logs" / "scout.log").read_text(encoding="utf-8")

    assert "bytes=" in written, "the size belongs in the log"
    assert "open chrome" not in written, "the transcript must not be at INFO"


# Choosing an engine


def test_the_default_keeps_transcription_on_the_device() -> None:
    assert Settings().stt_engine == "local"


def test_choosing_groq_does_not_need_a_model_or_a_network() -> None:
    """Building the cloud engine contacts nothing: a network failure belongs to
    the moment of use, not to startup."""
    transcriber = transcriber_for(Settings(stt_engine="groq"))

    assert isinstance(transcriber, Transcriber)


def test_choosing_local_without_a_model_fails_at_once() -> None:
    """The opposite case, and deliberately so: a missing model is a setup
    problem the user can fix, and finding out at startup beats finding out
    mid-sentence."""
    with pytest.raises(TranscriptionError, match="fetch_models"):
        transcriber_for(Settings(stt_engine="local", stt_model="small"))


# Falling back


class Failing:
    name = "failing"

    def __init__(self, *, retryable: bool) -> None:
        self.retryable = retryable
        self.calls = 0

    async def transcribe(
        self, audio: bytes | bytearray, *, language: str | None = None
    ) -> Transcript:
        self.calls += 1
        raise TranscriptionError("nope", code="provider_unavailable", retryable=self.retryable)


class Working:
    name = "working"

    def __init__(self) -> None:
        self.calls = 0

    async def transcribe(
        self, audio: bytes | bytearray, *, language: str | None = None
    ) -> Transcript:
        self.calls += 1
        return Transcript("open chrome", "en-IN", 0.9, 1.0, "working")


async def test_a_temporary_cloud_failure_falls_back_to_the_local_engine() -> None:
    """A provider having a bad minute must not lose something the user said
    perfectly clearly."""
    primary, standby = Failing(retryable=True), Working()

    transcript = await FallbackTranscriber(primary, standby).transcribe(SPEECH)

    assert transcript.text == "open chrome"
    assert standby.calls == 1


async def test_a_rejected_key_is_not_hidden_by_a_fallback() -> None:
    """Falling back here would leave the user believing they are using the
    engine they configured, for as long as they never read the logs."""
    primary, standby = Failing(retryable=False), Working()

    with pytest.raises(TranscriptionError):
        await FallbackTranscriber(primary, standby).transcribe(SPEECH)

    assert standby.calls == 0


async def test_the_language_reaches_the_standby_too() -> None:
    class Remembering(Working):
        language: str | None = None

        async def transcribe(
            self, audio: bytes | bytearray, *, language: str | None = None
        ) -> Transcript:
            self.language = language
            return await super().transcribe(audio, language=language)

    standby = Remembering()

    await FallbackTranscriber(Failing(retryable=True), standby).transcribe(SPEECH, language="hi")

    assert standby.language == "hi"


def test_no_local_model_means_no_fallback_rather_than_no_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A machine that never ran the fetcher still gets the engine it asked
    for."""
    primary = Working()

    transcriber = with_local_fallback(primary, Settings(stt_model="small"))

    assert transcriber is primary
