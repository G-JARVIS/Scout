"""Masking the patterns the design spec names (T2.12).

`04-security-privacy.md`'s LLM02 row: "optional masking of phone numbers,
emails, Aadhaar and PAN patterns". The tests that matter are the ones about
what masking does *not* do -- it is not anonymisation, and a test suite that
only proved the happy cases would be making a promise this module cannot keep.
"""

from __future__ import annotations

import pytest

from scout.privacy import mask


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("call 9876543210", "1 phone number"),
        ("call +91 98765 43210", "1 phone number"),
        ("call +919876543210", "1 phone number"),
        ("call 098765-43210", "1 phone number"),
        ("mail me at ravi.kumar@college.ac.in", "1 email address"),
        ("aadhaar 2345 6789 0123", "1 aadhaar number"),
        ("aadhaar 234567890123", "1 aadhaar number"),
        ("pan ABCDE1234F", "1 PAN"),
    ],
)
def test_the_four_patterns_are_found(text: str, expected: str) -> None:
    assert mask(text).summary == expected


def test_the_masked_value_still_says_what_it_was() -> None:
    """A preview that reads "[masked] [masked]" tells the user nothing about
    whether to allow it, so each pattern keeps its recognisable end."""
    masked = mask("call 9876543210 or mail a@b.com")

    assert "[phone ...3210]" in masked.text
    assert "[email @b.com]" in masked.text
    assert "9876543210" not in masked.text
    assert "a@b.com" not in masked.text


def test_a_twelve_digit_number_is_an_aadhaar_not_a_phone_number() -> None:
    """Twelve digits contain a ten-digit run; the longer pattern has to win or
    an Aadhaar number is reported as a phone number with two digits spare."""
    masked = mask("2345 6789 0123")

    assert masked.counts == {"aadhaar number": 1}


def test_several_of_the_same_kind_are_all_masked_and_counted() -> None:
    masked = mask("ring 9876543210 or 9123456789")

    assert masked.counts == {"phone number": 2}
    assert masked.summary == "2 phone numbers"
    assert "98765" not in masked.text


def test_text_with_nothing_in_it_comes_back_unchanged() -> None:
    masked = mask("open the second window and read me the heading")

    assert masked.text == "open the second window and read me the heading"
    assert masked.counts == {}
    assert masked.found == 0
    assert masked.summary == "nothing matched"


@pytest.mark.parametrize(
    "text",
    [
        "the year 1234567890 is not a year",
        "order 1234567890123456 shipped",
        "version 1.2.3.4",
    ],
)
def test_a_number_that_is_not_one_of_these_patterns_is_left_alone(text: str) -> None:
    """Not because leaving it is safe, but because masking everything numeric
    makes the preview unreadable and the user stops reading it."""
    assert mask(text).text == text


def test_masking_is_not_anonymisation() -> None:
    """Stated as a test because it is the limit the preview exists to cover:
    a name, an address and an account number are all still here afterwards."""
    text = "Ravi Kumar, 42 Nehru Road, account 00123456789 at HDFC"

    assert mask(text).text == text


def test_an_email_in_a_sentence_keeps_the_sentence() -> None:
    masked = mask("Forward it to priya@example.org before Friday please.")

    assert masked.text == "Forward it to [email @example.org] before Friday please."


# --- Cards, keys and named passwords (T2.69) ---------------------------------


@pytest.mark.parametrize(
    "written", ["4111 1111 1111 1111", "4111-1111-1111-1111", "4111111111111111", "378282246310005"]
)
def test_a_card_number_keeps_only_its_last_four_digits(written: str) -> None:
    """Sixteen digits hold a twelve-digit run, so the card has to be looked for
    first or it is called an Aadhaar number and part of it stays."""
    masked = mask(f"card {written} exp 12/29")

    assert masked.text == f"card [card ...{written[-4:]}] exp 12/29"
    assert masked.counts == {"card number": 1}


# Assembled, not written out: see `test_memory.py`.
@pytest.mark.parametrize(
    "key",
    [
        "sk-" + "a1B2" * 6,
        "gsk_" + "a1B2" * 6,
        "ghp_" + "x" * 30,
        "AIza" + "a1B2" * 8,
        "AKIA" + "ABCD1234" * 2,
        ".".join(("eyJhbGciOiJIUzI1NiJ9", "eyJzdWIiOiIxIn0", "notasignature")),
    ],
)
def test_a_key_is_masked_whole(key: str) -> None:
    masked = mask(f"use {key} for now")

    assert masked.text == "use [key] for now"
    assert masked.counts == {"key": 1}


def test_a_private_key_is_masked_to_its_end() -> None:
    begin, end = ("-----" + word + " RSA PRIVATE KEY-----" for word in ("BEGIN", "END"))

    assert mask(f"a\n{begin}\nMIIabc\ndef==\n{end}\nb").text == "a\n[key]\nb"
    assert mask(f"a\n{begin}\nMIIabc\ndef==").text == "a\n[key]", "or to where it was cut"


@pytest.mark.parametrize("line", ["password: hunter2", "PASSWORD = hunter2", "otp: 482913"])
def test_a_value_beside_the_word_for_it_is_masked(line: str) -> None:
    masked = mask(f"user: ravi\n{line}\nhost: x")

    assert line.rsplit(maxsplit=1)[-1] not in masked.text
    assert masked.text.startswith("user: ravi\n")
    assert masked.text.endswith("\nhost: x")
    assert masked.counts == {"password": 1}
