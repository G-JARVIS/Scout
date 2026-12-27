"""What is worth offering to remember (F15 §4.8, T3.30)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from scout.memory.notice import REST, Noticer, worth_remembering


@pytest.mark.parametrize(
    ("said", "line", "kind"),
    [
        ("I use VS Code, how do I change the font?", "I use VS Code", "preference"),
        ("what is a good theme? I prefer dark colours", "I prefer dark colours", "preference"),
        ("by the way my name is Asha, what can you do", "my name is Asha", "fact"),
        ("explain this simply because I study commerce", "I study commerce", "fact"),
        ("I usually start at nine so plan my day", "I usually start at nine", "preference"),
        ("my editor is Neovim. open the docs", "my editor is Neovim", "fact"),
        ("mujhe chai pasand hai, ek recipe batao", "mujhe chai pasand hai", "preference"),
        ("main python use karti hoon, ek example do", "main python use karti hoon", "preference"),
        ("mera college Pune me hai, bus kab hai", "mera college Pune me hai", "fact"),
    ],
)
def test_a_lasting_thing_said_in_passing_is_noticed(said: str, line: str, kind: str) -> None:
    found = worth_remembering(said)

    assert found is not None
    assert (found.content, found.kind) == (line, kind)


@pytest.mark.parametrize(
    "said",
    [
        "what is the capital of France",
        "open chrome",
        "what is my name",
        "mera naam kya hai",
        "do I use VS Code?",
        # Not lasting.
        "I am tired, play something",
        "I work from home today, what is the weather",
        "I like this song, who sings it",
        "I use it a lot, open it",
        # Somebody else's words, or words for somebody else.
        "write to Ravi, I live in Pune now",
        "reply: sorry, I work on Sundays",
        'summarise "I prefer tea", please',
        "translate for me, I live in Pune",
        "summarise this\nI prefer tea\nand I live in Pune",
        # A number that could be anything.
        "my name is 9876543210, what now",
        "I prefer " + "very " * 30 + "long lines",
    ],
)
def test_everything_else_is_left_alone(said: str) -> None:
    assert worth_remembering(said) is None


def test_it_is_rare_and_never_says_the_same_line_twice() -> None:
    now = datetime(2026, 3, 14, 12, 0, tzinfo=UTC)
    clock = [now]
    noticer = Noticer(clock=lambda: clock[0])

    first = noticer.notice("I use VS Code, how do I fold a line")
    assert first is not None
    noticer.offered(first)
    assert noticer.notice("I prefer dark colours, any theme?") is None, "too soon"

    clock[0] = now + REST + timedelta(seconds=1)
    assert noticer.notice("i use vs code, what is a snippet") is None, "it was asked already"
    assert noticer.notice("I prefer dark colours, any theme?") is not None


def test_a_line_that_was_not_offered_does_not_start_the_rest() -> None:
    """The keeper refuses some lines, and another may still be worth asking about."""
    noticer = Noticer()

    assert noticer.notice("I use VS Code, any theme?") is not None
    assert noticer.notice("I prefer dark colours, any theme?") is not None
