"""Reading a time out of what somebody said (T2.15).

`F14-tasks-and-reminders.md` §4.2 and §4.3. Every case here is resolved against
one fixed moment -- Saturday 14 March 2026, 10:30 in the morning in Kolkata --
because "at six" means nothing without a now to measure it from, and a test
that used its own wall clock could only assert that something came back.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from scout.when import DEFAULT_ZONE, resolve, spoken

IST = ZoneInfo(DEFAULT_ZONE)
NOW = datetime(2026, 3, 14, 10, 30, tzinfo=IST)


def _said(text: str, *, zone: str = DEFAULT_ZONE) -> str | None:
    """What was resolved, as a local day and clock, or None."""
    moment = resolve(text, now=NOW, zone=zone)
    if moment is None:
        return None
    assert moment.tzinfo is not None, "a naive time cannot be stored or compared"
    return moment.astimezone(ZoneInfo(zone)).strftime("%a %d %H:%M")


# --- Relative times (§4.2: "in twenty minutes") -----------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("in twenty minutes", "Sat 14 10:50"),
        ("in 20 minutes", "Sat 14 10:50"),
        ("in a minute", "Sat 14 10:31"),
        ("in two hours", "Sat 14 12:30"),
        ("in an hour", "Sat 14 11:30"),
        ("after 45 minutes", "Sat 14 11:15"),
        # Hinglish puts the unit before the preposition.
        ("20 minute me", "Sat 14 10:50"),
        ("do ghante me", "Sat 14 12:30"),
        ("das minute baad", "Sat 14 10:40"),
    ],
)
def test_a_relative_time_is_counted_from_now(text: str, expected: str) -> None:
    assert _said(text) == expected


# --- Clock times ------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # A bare hour is the evening one: see the module docstring.
        ("at six", "Sat 14 18:00"),
        ("six", "Sat 14 18:00"),
        ("at 6", "Sat 14 18:00"),
        ("at 6:30", "Sat 14 18:30"),
        ("six o'clock", "Sat 14 18:00"),
        # Unless the part of day says otherwise.
        ("at seven in the morning", "Sun 15 07:00"),
        ("tonight at nine", "Sat 14 21:00"),
        ("at 12 noon", "Sat 14 12:00"),
        # A 24-hour clock is taken at its word.
        ("at 18:30", "Sat 14 18:30"),
        ("at 09:15", "Sun 15 09:15"),
        # An hour that has already gone moves to tomorrow -- a reminder in the
        # past is not a reminder (§4.2).
        ("at 9 am", "Sun 15 09:00"),
        ("at 10 am", "Sun 15 10:00"),
    ],
)
def test_a_clock_time_without_a_day(text: str, expected: str) -> None:
    assert _said(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("tomorrow at six", "Sun 15 18:00"),
        ("tomorrow morning at seven", "Sun 15 07:00"),
        ("today at 11", "Sat 14 23:00"),
        ("day after tomorrow at 4", "Mon 16 16:00"),
    ],
)
def test_a_day_that_was_named_is_the_day_used(text: str, expected: str) -> None:
    assert _said(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("kal shaam 6 baje", "Sun 15 18:00"),
        ("aaj raat 9 baje", "Sat 14 21:00"),
        ("subah 7 baje", "Sun 15 07:00"),
        ("parso dopahar 2 baje", "Mon 16 14:00"),
        ("raat 12 baje", "Sun 15 00:00"),
        ("kal subah 8 baje", "Sun 15 08:00"),
    ],
)
def test_hinglish_times(text: str, expected: str) -> None:
    """The brief's own example is "kal shaam 6 baje", and the first version of
    this module put it at six in the morning: "shaam" contains "am"."""
    assert _said(text) == expected


def test_an_absolute_time_is_taken_as_sent() -> None:
    """What a model is asked to send when it can work the time out itself."""
    assert _said("2026-03-20T09:00:00+05:30") == "Fri 20 09:00"
    assert _said("2026-03-20 09:00") == "Fri 20 09:00", "a naive time is the user's own zone"


def test_another_zone_resolves_in_that_zone() -> None:
    """`settings.timezone`: the same words, a different instant (§4.2)."""
    assert _said("at six", zone="Europe/London") == "Sat 14 18:00"
    assert resolve("at six", now=NOW, zone="Europe/London") != resolve("at six", now=NOW)


def test_a_zone_nobody_has_falls_back_rather_than_failing() -> None:
    """A typo in a settings file is not a reason to lose the reminder."""
    assert resolve("at six", now=NOW, zone="Mars/Olympus") == resolve("at six", now=NOW)


# --- What it refuses to guess (§4.3) ----------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "soon",
        "later",
        "next tuesday",
        "the usual time",
        "kal subah",
        "at 25 o'clock",
        "at 10:75",
    ],
)
def test_a_time_it_cannot_read_is_not_guessed(text: str) -> None:
    """§4.3: "A time Scout cannot resolve is not guessed." The task is still
    created; the reply says there is no reminder on it."""
    assert resolve(text, now=NOW) is None


# --- Reading it back (§4.2) -------------------------------------------------


@pytest.mark.parametrize(
    ("days", "hour", "minute", "expected"),
    [
        (0, 21, 0, "today at 9 pm"),
        (1, 18, 0, "tomorrow at 6 pm"),
        (1, 6, 30, "tomorrow at 6:30 am"),
        (3, 14, 30, "on Tuesday at 2:30 pm"),
        (20, 9, 0, "on 3 April at 9 am"),
    ],
)
def test_a_resolved_time_is_said_the_way_a_person_would(
    days: int, hour: int, minute: int, expected: str
) -> None:
    moment = (NOW + timedelta(days=days)).replace(hour=hour, minute=minute)

    assert spoken(moment.astimezone(UTC), now=NOW) == expected
