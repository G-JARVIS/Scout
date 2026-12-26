"""Tests for dictation clean-up (T1.24).

`F5-talk-to-type.md` §4.2: "deterministic text processing, not a model call, so
it cannot invent words". The test that matters most is the last one, which is
the only way to check a negative property like that: every word that comes out
was in what went in.
"""

from __future__ import annotations

import pytest

from scout.capabilities.cleanup import FILLERS, clean_up, presses_a_key


@pytest.mark.parametrize(
    ("said", "typed"),
    [
        ("this is a test", "This is a test."),
        ("um this is a test", "Um this is a test."),
        ("this is um a test", "This is a test."),
        ("this is, uh, a test", "This is, a test."),
        ("what is the time", "What is the time?"),
        ("kya time hua hai", "Kya time hua hai?"),
        ("send it today.", "Send it today."),
        ("is this working", "Is this working?"),
        ("   spaced   out   words ", "Spaced out words."),
        ("already capitalised", "Already capitalised."),
    ],
)
def test_cleaning_up(said: str, typed: str) -> None:
    assert clean_up(said) == typed


def test_nothing_in_nothing_out() -> None:
    assert clean_up("") == ""
    assert clean_up("    ") == ""


def test_a_passage_of_only_fillers_is_left_alone() -> None:
    """A person who sees their words vanish cannot tell whether dictation
    failed or heard something else entirely."""
    assert clean_up("um like um") == "um like um"


def test_a_filler_at_the_start_is_kept() -> None:
    """ "Like it or not" starts with a filler and is not one."""
    assert clean_up("like it or not we ship friday") == "Like it or not we ship friday."


def test_the_final_mark_is_not_doubled() -> None:
    assert clean_up("who is it?") == "Who is it?"
    assert clean_up("stop!") == "Stop!"


def test_clean_up_never_invents_a_word() -> None:
    """The guarantee F5 §4.2 asks for, checked the only way a negative can be:
    every word of the output appears in the input."""
    passages = [
        "um so basically the thing is like we need to ship this by friday",
        "kya matlab yaar this is actually fine",
        "send the report to the team and tell them about the delay",
        "what is the status of the pull request",
        "arre matlab achha theek hai",
    ]

    for passage in passages:
        cleaned = clean_up(passage)
        said = set(passage.lower().split())
        for word in cleaned.lower().replace(".", "").replace("?", "").split():
            assert word.strip(",") in {w.strip(",") for w in said}, (
                f"{word!r} is in the output but not in {passage!r}"
            )


def test_the_fillers_are_words_people_actually_say() -> None:
    """A guard against the list growing into ordinary vocabulary: nothing in it
    may be a word a sentence needs."""
    needed = {"the", "a", "is", "it", "this", "that", "and", "to", "be", "not", "do", "no"}

    assert FILLERS & needed == set()


@pytest.mark.parametrize("heard", ["um\num", "um\tlike", "send it\nnow"])
def test_what_is_typed_never_holds_a_key(heard: str) -> None:
    """F5 AC8: no Enter and no Tab, whichever way the passage was tidied."""
    assert not presses_a_key(clean_up(heard))
