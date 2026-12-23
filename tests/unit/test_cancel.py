"""Tests for cancellation and hard mute (T1.32, T1.11).

`03-command-pipeline.md` §5 is one sentence -- "The user can cancel at any
point with Esc or by saying 'stop'" -- and the tests here are about the part
that sentence implies rather than says: a cancelled turn performs no further
action. Stopping the audio is the cosmetic half.
"""

from __future__ import annotations

import asyncio

import pytest

from scout.audio.capture import MutedError
from scout.audio.mute import Microphone
from scout.cancel import STOP_WORDS, Cancellation, CancelledBy, is_stop_word

# What counts as "stop"


@pytest.mark.parametrize("said", ["stop", "Stop.", "cancel that", "rehne do", "ruko", "forget it"])
def test_a_whole_stop_is_a_stop(said: str) -> None:
    assert is_stop_word(said)


@pytest.mark.parametrize(
    "said",
    [
        "stop the music",
        "stop spotify",
        "cancel my meeting",
        "don't stop",
        "band karo music",
    ],
)
def test_a_stop_inside_a_command_is_not_a_cancellation(said: str) -> None:
    """ "stop the music" is a command about music. Treating it as a
    cancellation would make a media plugin impossible to use by voice."""
    assert not is_stop_word(said)


def test_the_stop_words_are_all_lower_case() -> None:
    # Compared case-folded, so a capital in the list would be a word that
    # never matches.
    assert all(word == word.casefold() for word in STOP_WORDS)


# Stopping a turn


async def test_every_registered_stage_is_stopped() -> None:
    cancellation = Cancellation()
    stopped: list[str] = []
    cancellation.on_cancel(lambda: stopped.append("capture"))
    cancellation.on_cancel(lambda: stopped.append("playback"))

    cancellation.cancel(CancelledBy.ESCAPE)

    assert stopped == ["capture", "playback"]
    assert cancellation.by is CancelledBy.ESCAPE


async def test_a_stage_registered_after_the_cancellation_is_stopped_at_once() -> None:
    """The race this exists to lose safely: a stage that started while the
    cancellation was in flight would otherwise keep going."""
    cancellation = Cancellation()
    cancellation.cancel()
    stopped: list[str] = []

    cancellation.on_cancel(lambda: stopped.append("late"))

    assert stopped == ["late"]


async def test_one_stage_failing_does_not_leave_the_rest_running() -> None:
    cancellation = Cancellation()
    stopped: list[str] = []

    def explode() -> None:
        raise RuntimeError("the device was already closed")

    cancellation.on_cancel(explode)
    cancellation.on_cancel(lambda: stopped.append("playback"))
    cancellation.cancel()

    assert stopped == ["playback"]


async def test_cancelling_twice_changes_nothing() -> None:
    cancellation = Cancellation()
    stopped: list[str] = []
    cancellation.on_cancel(lambda: stopped.append("once"))

    cancellation.cancel(CancelledBy.ESCAPE)
    cancellation.cancel(CancelledBy.SPOKEN)

    assert stopped == ["once"]
    assert cancellation.by is CancelledBy.ESCAPE, "the first reason is the real one"


async def test_a_cancelled_turn_refuses_to_carry_on() -> None:
    """Raised rather than returned, so a caller cannot carry on by ignoring a
    bool -- which is exactly what a stage about to run a tool must not do."""
    cancellation = Cancellation()
    cancellation.cancel()

    with pytest.raises(asyncio.CancelledError):
        cancellation.guard()


async def test_an_uncancelled_turn_carries_on() -> None:
    Cancellation().guard()


async def test_waiting_reports_what_stopped_the_turn() -> None:
    cancellation = Cancellation()

    async def stop_soon() -> None:
        await asyncio.sleep(0)
        cancellation.cancel(CancelledBy.NEW_TRIGGER)

    async with asyncio.TaskGroup() as group:
        group.create_task(stop_soon())
        waiter = group.create_task(cancellation.wait())

    assert waiter.result() is CancelledBy.NEW_TRIGGER


# Hard mute (F1 §4.6)


def test_muting_releases_the_device() -> None:
    """ "a muted Scout is mute in the operating system's eyes too": the device
    is closed, not merely ignored."""
    released: list[str] = []
    microphone = Microphone(release=lambda: released.append("closed"))

    microphone.set_muted(True)

    assert released == ["closed"]


def test_the_device_is_released_before_anyone_is_told() -> None:
    """By the time the shell draws a muted microphone, the device is closed."""
    order: list[str] = []
    microphone = Microphone(
        release=lambda: order.append("released"),
        on_change=lambda _state: order.append("told"),
    )

    microphone.set_muted(True)

    assert order == ["released", "told"]


def test_a_muted_microphone_never_reports_listening() -> None:
    microphone = Microphone(is_listening=lambda: True)

    state = microphone.set_muted(True)

    assert state.muted is True
    assert state.listening is False


def test_unmuting_does_not_open_anything_by_itself() -> None:
    """The wake-word listener opens the device when its gate arms; unmuting
    only removes the reason it was closed."""
    opened: list[str] = []
    microphone = Microphone(release=lambda: opened.append("released"))
    microphone.set_muted(True)
    opened.clear()

    microphone.set_muted(False)

    assert opened == []


def test_a_capture_while_muted_is_refused() -> None:
    microphone = Microphone()
    microphone.set_muted(True)

    with pytest.raises(MutedError):
        microphone.guard()


def test_the_change_is_reported_once_per_change() -> None:
    changes: list[bool] = []
    microphone = Microphone(on_change=lambda state: changes.append(state.muted))

    microphone.set_muted(True)
    microphone.set_muted(True)
    microphone.set_muted(False)

    assert changes == [True, False]
