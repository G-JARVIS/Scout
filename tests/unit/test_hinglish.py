"""Tests for the Hinglish vocabulary (T1.8).

Finding Hindi words in a sentence is easy. The work is not finding them in
English, so most of this file is English phrases that must come back as
English: "band" is a Hindi word for closed and an English word for a group of
musicians, "do" means two, "main" means I, "kal" means both yesterday and
tomorrow. A word list without that discipline marks "open the band website" as
Hinglish, and the brain then gets the wrong prompt for the rest of the turn.
"""

from __future__ import annotations

import pytest

from scout.stt import language_of, looks_hinglish, markers_in
from scout.stt.hinglish import AMBIGUOUS, HINT, STRONG

# Hinglish that must be recognised. The first five are `F2-speech-to-text.md`
# §11's own evaluation commands.
HINGLISH = [
    "chrome kholo",
    "volume thirty kar do",
    "gaana chala do youtube pe",
    "mujhe python decorators samjhao",
    "kal ka kaam kya tha",
    "notepad band karo",
    "jaldi se batao kitna time hua",
    "thoda zyada volume karo",
    "mujhe kuch dikhao",
    "yeh file kholo",
    "nahi, woh wala",
    "kaise karu yeh",
]

# English that must stay English. Several are chosen because they contain a
# word that is also Hindi.
ENGLISH = [
    "open chrome",
    "set volume to thirty",
    "what's the time",
    "search for python decorators",
    "play music on youtube",
    "open the band website",
    "do the thing again",
    "show me the main window",
    "what do I do now",
    "turn the volume down",
    "close all the tabs",
    "take a screenshot of the main screen",
    "run the ab test report",
    "the band played all day",
    "send this to the team",
    "what was the work yesterday",
]


@pytest.mark.parametrize("text", HINGLISH)
def test_hinglish_commands_are_recognised(text: str) -> None:
    strong, ambiguous = markers_in(text)
    assert looks_hinglish(text), f"no markers found; strong={strong} ambiguous={ambiguous}"


@pytest.mark.parametrize("text", ENGLISH)
def test_english_commands_are_not_mistaken_for_hinglish(text: str) -> None:
    """The half of this that is easy to get wrong."""
    strong, ambiguous = markers_in(text)
    assert not looks_hinglish(text), f"read as Hinglish; strong={strong} ambiguous={ambiguous}"


def test_one_word_english_does_not_have_is_enough() -> None:
    assert looks_hinglish("kholo")
    assert looks_hinglish("samjhao please")


def test_one_shared_word_is_not_enough() -> None:
    """ "do" alone is "do the dishes", not Hinglish."""
    assert not looks_hinglish("do it")
    assert not looks_hinglish("the band")
    assert not looks_hinglish("work from home")


def test_two_shared_words_are_enough() -> None:
    """ "volume thirty kar do" has no word English lacks, and is plainly
    Hinglish."""
    assert looks_hinglish("volume thirty kar do")


def test_the_lists_do_not_overlap() -> None:
    """A word is either one English does not have or one it does. Both would
    make the two-marker rule meaningless for it."""
    assert set() == STRONG & AMBIGUOUS


def test_no_ordinary_english_word_is_in_either_list() -> None:
    """The guard that keeps this honest as the lists grow.

    These are words that appear in ordinary English prose. One of them in
    `STRONG` would mark every other English sentence as Hinglish; two in
    `AMBIGUOUS` would do the same more slowly.
    """
    everyday = {
        "the",
        "a",
        "an",
        "and",
        "or",
        "is",
        "are",
        "was",
        "were",
        "be",
        "to",
        "of",
        "in",
        "on",
        "at",
        "it",
        "this",
        "that",
        "for",
        "with",
        "me",
        "my",
        "you",
        "all",
        "day",
        "time",
        "work",
        "open",
        "close",
        "play",
        "show",
        "send",
        "run",
        "set",
        "main",
        "ab",
        "no",
        "so",
        "up",
        "down",
    }
    assert STRONG & everyday == set(), "a common English word is treated as proof of Hinglish"
    assert AMBIGUOUS & everyday == set(), "a common English word counts towards Hinglish"


def test_markers_say_which_words_decided_it() -> None:
    """Returned rather than counted, so a failing test can say why."""
    strong, ambiguous = markers_in("volume thirty kar do")

    assert strong == set()
    assert ambiguous == {"kar", "do"}


def test_the_check_ignores_case_and_punctuation() -> None:
    assert looks_hinglish("Chrome Kholo!")
    assert looks_hinglish("kholo, please.")


# How the language is decided, with the vocabulary in place


def test_whisper_calling_hinglish_english_is_corrected() -> None:
    """The case the code alone cannot catch, and the reason this module
    exists: Whisper labels "chrome kholo" as English about as often as not."""
    assert language_of("en", "chrome kholo") == "hinglish"


def test_english_labelled_english_stays_english() -> None:
    assert language_of("en", "open chrome") == "en-IN"


def test_devanagari_still_wins() -> None:
    """Script beats vocabulary: Hindi written in its own script is Hindi, not
    Hinglish, whatever Latin words sit beside it."""
    assert language_of("en", "chrome खोलो") == "hi-IN"


def test_an_indic_code_is_still_enough_on_its_own() -> None:
    """A transcript with no recognised markers is still Hinglish if Whisper
    said so — the vocabulary adds to the rule rather than replacing it."""
    assert language_of("hi", "ek do teen") == "hinglish"


# The decoder hint


def test_the_hint_carries_the_spellings_the_router_will_expect() -> None:
    """Whisper leans towards English spellings of Hindi words without it, and
    "cholo" is a command the router cannot match."""
    for word in ("kholo", "kar do", "chala do", "samjhao"):
        assert word in HINT, f"{word} is not in the hint"


def test_the_hint_reads_like_speech() -> None:
    """Whisper is biased by text that reads like what it is about to hear, so
    the hint is sentences rather than a word list."""
    assert HINT.count(".") >= 5
    assert "," not in HINT.split(".")[0], "the first sentence should be a sentence"


def test_the_hint_is_short_enough_to_pay_for_on_every_decode() -> None:
    """It costs tokens on every single transcription, and Whisper's prompt
    window is 224 tokens. A rough four characters a token leaves plenty of
    room, and keeps someone from pasting a dictionary in here later."""
    assert len(HINT) < 400, f"the hint is {len(HINT)} characters"


def test_every_hint_phrase_is_recognised_by_the_vocabulary() -> None:
    """The two halves of this module agree: the phrases the decoder is biased
    towards are phrases the detector would call Hinglish."""
    for phrase in HINT.split("."):
        if phrase.strip():
            assert looks_hinglish(phrase), (
                f"the hint contains {phrase.strip()!r}, which reads as English"
            )
