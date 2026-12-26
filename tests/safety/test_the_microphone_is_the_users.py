"""Unwanted listening (`04-security-privacy.md` §3).

> Mic picks up private talk -- push-to-talk by default; wake word runs on the
> device; visible mic state; hard mute.

`test_audio_is_not_kept.py` covers what happens to audio Scout has recorded.
This covers whether it should have been recording at all, which is the half a
person actually worries about: the default, the mute, and whether anything the
microphone hears leaves the laptop before a person asked for it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scout.audio.capture import Capture, MutedError
from scout.audio.source import MemorySource
from scout.config.settings import Settings, WakeWordKind
from scout.ipc.messages import HelloOkPayload, MicMutePayload, StateChangedPayload

CORE = Path(__file__).resolve().parents[2] / "core" / "src" / "scout"


def test_the_wake_word_runs_on_this_machine() -> None:
    """`bundled` is a model file on disk, not a service.

    The three values a user can choose are off, bundled and a path to their
    own model -- none of which is "a provider listens for it".
    """
    choice = Settings().wake_word_choice

    assert choice.kind in (WakeWordKind.BUNDLED, WakeWordKind.OFF)


def test_nothing_in_the_audio_path_can_reach_a_network() -> None:
    """The strongest form of "runs on the device": there is no client there.

    Read as imports rather than behaviour, because an upload added to the
    capture path would be a new import and nothing else.
    """
    offending: list[str] = []
    for path in sorted((CORE / "audio").rglob("*.py")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith(("import ", "from ")) and any(
                word in line for word in ("httpx", "requests", "urllib", "socket", "websockets")
            ):
                offending.append(f"{path.name}: {line.strip()}")

    assert not offending


def test_the_wake_word_is_off_on_battery_unless_it_is_turned_on() -> None:
    """A laptop in a bag is a laptop nobody is talking to (F2 §4.3)."""
    assert Settings().wake_word_on_battery is False


async def test_a_hard_mute_is_not_a_setting_that_can_be_ignored() -> None:
    """Muted means the stream never opens, not that the frames are dropped.

    Dropping frames is the version of mute that a bug turns back on. This one
    cannot record while muted because there is nothing to record from.
    """
    source = MemorySource([b"\x00\x00" * 160] * 10)

    capture = Capture(source=source, detector=_Everything(), muted=True)

    with pytest.raises(MutedError):
        await capture.run()

    assert source.closed is False, "a muted microphone is never opened, so never closed"


def test_the_shell_is_told_the_microphone_state() -> None:
    """ "Visible mic state": the panel cannot draw what it is not sent.

    `hello.ok` carries `muted` and `state.changed` carries the orb's state, so
    the indicator is a fact from the core rather than something the shell
    infers from silence. The shell can also set it (`mic.mute`), which is the
    hard mute a person reaches for.
    """
    assert "muted" in HelloOkPayload.model_fields
    assert "muted" in MicMutePayload.model_fields
    assert "state" in StateChangedPayload.model_fields


class _Everything:
    """A detector that hears speech in anything, so a capture would fill up."""

    def is_speech(self, frame: bytes) -> bool:
        return True

    def reset(self) -> None:
        return None
