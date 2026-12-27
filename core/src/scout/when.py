"""Turning a spoken time into an instant (T2.15).

`F14-tasks-and-reminders.md` §4.2 and §4.3 are the whole brief:

> A relative time ("in twenty minutes", "tomorrow at six") is resolved once, at
> creation, and the resolved time is read back in the reply, so a
> misunderstanding is heard immediately rather than at six.

> A time Scout cannot resolve is not guessed.

So this module answers with an instant or with nothing, and never with its best
idea. Two things follow from that.

**It is a table, not a language model.** The phrases it knows are the ones F14
§11 asks for, in English and in Hinglish, plus the absolute times a model
sends. Anything else is unresolved, the task is created without a reminder, and
the user is told -- which is a better failure than a reminder at the wrong six.

**A bare hour means the evening one.** "At six" is 6 pm to almost everybody who
says it, and "shaam 6 baje" says so outright; a morning word is what makes it 6
am. If that hour has already gone today and no day was named, it moves to
tomorrow, because a reminder in the past is not a reminder. Every one of these
choices is read back to the user in the same breath, which is what makes a
wrong guess cheap (§4.2).
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Final
from zoneinfo import ZoneInfo

__all__ = ["DEFAULT_ZONE", "day_bounds", "day_of", "resolve", "spoken", "today_in"]

DEFAULT_ZONE: Final = "Asia/Kolkata"
"""Where Scout is being written, and the default `settings.timezone` (§4.2)."""

NUMBERS: Final[dict[str, int]] = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "fifteen": 15,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "forty five": 45,
    "fifty": 50,
    "sixty": 60,
    # Hinglish, in the spellings people type and speech-to-text returns.
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "chaar": 4,
    "paanch": 5,
    "panch": 5,
    "che": 6,
    "chhe": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
    "das": 10,
    "bees": 20,
    "pandrah": 15,
    "tees": 30,
}

DAYS: Final[dict[str, int]] = {
    "today": 0,
    "aaj": 0,
    "tonight": 0,
    "tomorrow": 1,
    "kal": 1,
    "parso": 2,
    "day after tomorrow": 2,
}
"""`kal` is both yesterday and tomorrow in Hindi. A reminder is for tomorrow."""

MORNING: Final = ("morning", "subah", "am")
EVENING: Final = ("evening", "shaam", "afternoon", "dopahar", "pm", "noon")
NIGHT: Final = ("night", "raat", "tonight")


def _says(text: str, words: tuple[str, ...]) -> bool:
    """Whole words only.

    `"am" in "kal shaam 6 baje"` is true, and it put that reminder at six in the
    morning -- the one hour the phrase rules out.
    """
    return any(re.search(rf"\b{word}\b", text) for word in words)


_RELATIVE = re.compile(
    r"\b(?:in|after)\s+(?P<count>[a-z]+(?: [a-z]+)?|\d+)\s*"
    r"(?P<unit>minutes?|mins?|hours?|hrs?|ghante?|ghanta|minute)\b"
)
_RELATIVE_HINGLISH = re.compile(
    r"\b(?P<count>[a-z]+|\d+)\s*(?P<unit>minutes?|mins?|ghante?|ghanta|hours?)\s+(?:me|mein|baad)\b"
)
_CLOCK = re.compile(r"\b(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<meridiem>am|pm)?\b")
_LEADING_ZERO = re.compile(r"\b0\d")
_HOUR_WORD = re.compile(r"\b(?P<word>[a-z]+)\s+(?:o'?clock|baje)\b")
_BARE_HOUR_WORD = re.compile(r"\b(?:at|by)\s+(?P<word>[a-z]+)\b")
_ANY_HOUR_WORD = re.compile(r"\b(?P<word>[a-z]+)\b")


def resolve(value: str, *, now: datetime, zone: str = DEFAULT_ZONE) -> datetime | None:
    """The instant a phrase names, in UTC, or None if it names none.

    Args:
        value: What the model or the user said: an ISO 8601 time, a relative
            phrase, or a clock time with an optional day and part of day.
        now: The moment to resolve against, so that a test and a reminder are
            resolved by the same code.
        zone: The user's time zone, from `settings.timezone`.

    Returns:
        An aware `datetime` in UTC, or None when nothing here recognised it.
    """
    text = " ".join(value.lower().split())
    if not text:
        return None

    try:
        where = ZoneInfo(zone)
    except Exception:  # noqa: BLE001 - an unknown zone name is the user's typo
        where = ZoneInfo(DEFAULT_ZONE)

    here = now.astimezone(where)
    absolute = _absolute(text, where)
    if absolute is not None:
        return absolute.astimezone(UTC)

    relative = _relative(text, here)
    if relative is not None:
        return relative.astimezone(UTC)

    clock = _clock(text, here)
    return None if clock is None else clock.astimezone(UTC)


def _absolute(text: str, where: ZoneInfo) -> datetime | None:
    """An ISO 8601 time, which is what a model is asked to send (§4.2)."""
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=where)


def _count(word: str) -> int | None:
    if word.isdigit():
        return int(word)
    return NUMBERS.get(word)


def _relative(text: str, here: datetime) -> datetime | None:
    """ "In twenty minutes", "20 minute me", "do ghante me"."""
    for pattern in (_RELATIVE, _RELATIVE_HINGLISH):
        found = pattern.search(text)
        if found is None:
            continue
        count = _count(found["count"]) or _count(found["count"].split()[-1])
        if count is None:
            continue
        unit = found["unit"]
        minutes = count * 60 if unit.startswith(("hour", "hr", "ghant")) else count
        return here + timedelta(minutes=minutes)
    return None


def _hour(text: str) -> tuple[int, int, str | None] | None:
    """The hour, the minute and the meridiem a phrase names."""
    digits = _CLOCK.search(text)
    if digits is not None:
        hour = int(digits["hour"])
        minute = int(digits["minute"] or 0)
        if hour > 23 or minute > 59:  # noqa: PLR2004 - a clock has 24 hours
            return None
        return hour, minute, digits["meridiem"]

    # In order: "six o'clock" and "6 baje" first, then "at six", then a bare
    # "six" -- which reaches here only because a count ("in six minutes") was
    # already taken by `_relative`.
    for pattern in (_HOUR_WORD, _BARE_HOUR_WORD, _ANY_HOUR_WORD):
        for spoken in pattern.finditer(text):
            hour = NUMBERS.get(spoken["word"], 0)
            if 1 <= hour <= 12:  # noqa: PLR2004 - a clock face
                return hour, 0, None
    return None


def _clock(text: str, here: datetime) -> datetime | None:
    """A clock time, with the day and the part of day the phrase names."""
    parts = _hour(text)
    if parts is None:
        return None
    hour, minute, meridiem = parts

    if meridiem == "pm" and hour < 12:  # noqa: PLR2004 - 12 pm is noon already
        hour += 12
    elif meridiem == "am" and hour == 12:  # noqa: PLR2004 - 12 am is midnight
        hour = 0
    elif meridiem is None and hour <= 12 and not _LEADING_ZERO.search(text):  # noqa: PLR2004
        # A bare hour, which means the evening one unless the words say
        # otherwise -- except when it was written with a leading zero, which is
        # somebody using a 24-hour clock and meaning exactly what they wrote.
        hour = _from_words(text, hour)

    named = _day(text)
    when = here.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if named is not None:
        return when + timedelta(days=named)
    # No day was named: the next time that clock reads this, which is tomorrow
    # if it has already gone today.
    return when if when > here else when + timedelta(days=1)


def _from_words(text: str, hour: int) -> int:
    """Which six they meant, from the part of day they named."""
    if _says(text, NIGHT):
        return 0 if hour == 12 else (hour + 12 if hour >= 8 else hour)  # noqa: PLR2004 - 8 pm on
    if _says(text, MORNING):
        return 0 if hour == 12 else hour  # noqa: PLR2004 - 12 in the morning is midnight
    if _says(text, EVENING) or hour < 12:  # noqa: PLR2004 - see the docstring
        return hour + 12 if hour < 12 else hour  # noqa: PLR2004
    return hour


def _day(text: str) -> int | None:
    for word, offset in sorted(DAYS.items(), key=lambda pair: -len(pair[0])):
        if re.search(rf"\b{re.escape(word)}\b", text):
            return offset
    return None


def today_in(zone: str) -> str:
    """The date where the user is, as `YYYY-MM-DD`."""
    return day_of(datetime.now(UTC), zone)


def day_of(moment: datetime, zone: str) -> str:
    """The date it was at that moment where the user is, as `YYYY-MM-DD`."""
    return moment.astimezone(_place(zone)).date().isoformat()


def day_bounds(day: str, zone: str) -> tuple[str, str]:
    """Where a day begins and ends, in UTC, as the store writes `created_at`.

    Raises:
        OverflowError: No calendar reaches that day.
    """
    first = date.fromisoformat(day)
    start, end = (
        datetime.combine(each, time.min, tzinfo=_place(zone)).astimezone(UTC).isoformat()
        for each in (first, first + timedelta(days=1))
    )
    return start, end


def _place(zone: str) -> ZoneInfo:
    try:
        return ZoneInfo(zone)
    except Exception:  # noqa: BLE001 - an unknown zone name is the user's typo
        return ZoneInfo(DEFAULT_ZONE)


def spoken(moment: datetime, *, now: datetime, zone: str = DEFAULT_ZONE) -> str:
    """A resolved time as a person would say it, for reading back (§4.2).

    The reading back is the whole safety net under this module: a time nobody
    hears is a time nobody can correct, and §4.2 wants a misunderstanding heard
    "immediately rather than at six".
    """
    where = _place(zone)
    there = moment.astimezone(where)
    today = now.astimezone(where).date()
    days = (there.date() - today).days
    clock = there.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ").lower()

    if days == 0:
        return f"today at {clock}"
    if days == 1:
        return f"tomorrow at {clock}"
    if 2 <= days <= 6:  # noqa: PLR2004 - within the week, a weekday name is clearer than a date
        return f"on {there.strftime('%A')} at {clock}"
    return f"on {there.strftime('%d %B').lstrip('0')} at {clock}"
