"""Tests for tool argument validation (T1.16).

The rule is **reject, never coerce**, and most of this file is the cases where
coercing would be easy and wrong. Arguments reach a tool from the rule router
and from an LLM, and `04-security-privacy.md` treats both as untrusted.
"""

from __future__ import annotations

import pytest

from scout.sdk import MAX_STRING, SchemaError, ValidationError, validate_arguments
from scout.sdk.schema import Parameter

VOLUME = {"percent": {"type": "integer", "minimum": 0, "maximum": 100}}
SEARCH = {"query": {"type": "string", "maxLength": 500}}
MEDIA = {"key": {"type": "string", "enum": ["play_pause", "next", "previous", "stop"]}}


def test_arguments_that_fit_pass_through_unchanged() -> None:
    assert validate_arguments(SEARCH, {"query": "python decorators"}) == {
        "query": "python decorators"
    }


# Reject, never coerce


def test_a_number_in_a_string_is_not_a_number() -> None:
    """The headline case. "30" is what an LLM sends when it has not read the
    schema, and converting it here is how a tool starts receiving arguments
    nobody checked."""
    with pytest.raises(ValidationError, match="percent must be a number, not str"):
        validate_arguments(VOLUME, {"percent": "30"})


def test_a_float_is_not_a_whole_number() -> None:
    with pytest.raises(ValidationError, match="whole number"):
        validate_arguments(VOLUME, {"percent": 30.5})


def test_true_is_not_one() -> None:
    """`isinstance(True, int)` is true in Python, so this needs its own check
    or `percent=True` sets the volume to 1."""
    with pytest.raises(ValidationError, match="must be a number, not bool"):
        validate_arguments(VOLUME, {"percent": True})


def test_a_number_is_not_a_string() -> None:
    with pytest.raises(ValidationError, match="query must be a string, not int"):
        validate_arguments(SEARCH, {"query": 30})


def test_a_list_is_not_a_string() -> None:
    with pytest.raises(ValidationError, match="must be a string, not list"):
        validate_arguments(SEARCH, {"query": ["python", "decorators"]})


def test_a_nested_object_is_not_a_string() -> None:
    with pytest.raises(ValidationError, match="must be a string, not dict"):
        validate_arguments(SEARCH, {"query": {"text": "python"}})


def test_none_is_not_a_value() -> None:
    with pytest.raises(ValidationError, match="must be a string, not NoneType"):
        validate_arguments(SEARCH, {"query": None})


# Bounds


def test_a_value_under_the_minimum_is_refused() -> None:
    with pytest.raises(ValidationError, match="under the minimum"):
        validate_arguments(VOLUME, {"percent": -10})


def test_a_value_over_the_maximum_is_refused() -> None:
    with pytest.raises(ValidationError, match="over the maximum"):
        validate_arguments(VOLUME, {"percent": 500})


def test_the_bounds_themselves_are_allowed() -> None:
    assert validate_arguments(VOLUME, {"percent": 0})
    assert validate_arguments(VOLUME, {"percent": 100})


def test_a_string_over_its_declared_length_is_refused() -> None:
    with pytest.raises(ValidationError, match="over the 500 declared"):
        validate_arguments(SEARCH, {"query": "x" * 501})


def test_a_string_is_capped_even_when_the_manifest_forgot() -> None:
    """A tool with no declared length still cannot be handed a megabyte."""
    with pytest.raises(ValidationError, match=f"over the {MAX_STRING}"):
        validate_arguments({"query": {"type": "string"}}, {"query": "x" * (MAX_STRING + 1)})


def test_a_value_outside_the_declared_choices_is_refused() -> None:
    with pytest.raises(ValidationError, match="must be one of"):
        validate_arguments(MEDIA, {"key": "eject"})


def test_a_declared_choice_is_allowed() -> None:
    assert validate_arguments(MEDIA, {"key": "play_pause"})


# Arguments that should not be there at all


def test_an_undeclared_argument_is_refused() -> None:
    """What an LLM inventing a parameter looks like."""
    with pytest.raises(ValidationError, match="force is not a parameter"):
        validate_arguments(VOLUME, {"percent": 30, "force": True})


def test_a_missing_required_argument_is_refused() -> None:
    with pytest.raises(ValidationError, match="percent is required"):
        validate_arguments(VOLUME, {})


def test_an_optional_argument_may_be_left_out() -> None:
    params = {"query": {"type": "string"}, "safe": {"type": "boolean", "optional": True}}

    assert validate_arguments(params, {"query": "cats"}) == {"query": "cats"}


def test_every_problem_is_reported_at_once() -> None:
    """A call that is wrong in three ways says so once, rather than three
    round trips through the loop."""
    params = {**VOLUME, "device": {"type": "string"}}

    with pytest.raises(ValidationError) as caught:
        validate_arguments(params, {"percent": "loud", "extra": 1})

    assert len(caught.value.problems) == 3
    assert any("device is required" in problem for problem in caught.value.problems)


# Declarations that are themselves wrong


def test_an_unknown_type_is_a_schema_error() -> None:
    """The plugin's fault, not the caller's, and a different exception so the
    loop does not retry it."""
    with pytest.raises(SchemaError, match="expected one of"):
        validate_arguments({"path": {"type": "object"}}, {"path": "x"})


def test_a_declaration_that_is_not_a_table_is_a_schema_error() -> None:
    with pytest.raises(SchemaError, match="must be declared as a table"):
        validate_arguments({"query": "string"}, {"query": "x"})


def test_a_length_over_the_cap_is_a_schema_error() -> None:
    """A plugin cannot declare a value longer than the Guard could show in a
    confirmation."""
    with pytest.raises(SchemaError, match="over the"):
        validate_arguments({"query": {"type": "string", "maxLength": 100_000}}, {"query": "x"})


def test_choices_on_a_number_are_a_schema_error() -> None:
    with pytest.raises(SchemaError, match="enum on a integer"):
        validate_arguments({"n": {"type": "integer", "enum": ["1"]}}, {"n": 1})


def test_a_tool_with_no_parameters_takes_none() -> None:
    """`lock_screen` takes nothing, so anything at all is wrong."""
    assert validate_arguments({}, {}) == {}

    with pytest.raises(ValidationError, match="not a parameter"):
        validate_arguments({}, {"now": True})


# URLs (`04-security-privacy.md` §4: http(s) only)

URL = {"url": {"type": "string", "format": "url", "maxLength": 2000}}


@pytest.mark.parametrize(
    "url",
    [
        "file:///C:/Windows/System32",
        "javascript:alert(1)",
        "ms-settings:privacy",
        "data:text/html,<script>",
        "vbscript:msgbox",
        "FILE:///C:/",
        "jAvAsCrIpT:alert(1)",
    ],
)
def test_only_http_and_https_are_accepted(url: str) -> None:
    """An allow-list, not a block-list: the set of schemes Windows will act on
    grows with every installed application and is not knowable from here."""
    with pytest.raises(ValidationError, match="only opens http"):
        validate_arguments(URL, {"url": url})


@pytest.mark.parametrize("url", ["https://example.com", "http://localhost:8000/path?q=1"])
def test_web_addresses_are_accepted(url: str) -> None:
    assert validate_arguments(URL, {"url": url})


def test_a_bare_word_is_not_a_url() -> None:
    with pytest.raises(ValidationError, match="must be a full web address"):
        validate_arguments(URL, {"url": "example.com"})


def test_a_url_with_no_host_is_refused() -> None:
    with pytest.raises(ValidationError, match="no host"):
        validate_arguments(URL, {"url": "https:///nowhere"})


def test_an_unknown_format_is_a_schema_error() -> None:
    with pytest.raises(SchemaError, match="expected one of"):
        validate_arguments({"x": {"type": "string", "format": "email"}}, {"x": "a@b.c"})


def test_a_format_on_a_number_is_a_schema_error() -> None:
    with pytest.raises(SchemaError, match="format on a integer"):
        validate_arguments({"x": {"type": "integer", "format": "url"}}, {"x": 1})


# How many words a slot may take (T2.35)


def test_a_phrase_slot_declares_how_many_words_it_holds() -> None:
    declared = Parameter.declared("query", {"type": "string", "maxWords": 12})

    assert declared.max_words == 12


@pytest.mark.parametrize("asked", [0, -1, 13, 2000, "many", True, 4.5])
def test_a_word_limit_outside_the_range_is_the_plugin_s_fault(asked: object) -> None:
    """Validated rather than ignored: an unread key reads as a limit that was
    raised, and the slot would quietly stay at the default four."""
    with pytest.raises(SchemaError, match="maxWords"):
        Parameter.declared("query", {"type": "string", "maxWords": asked})


def test_a_parameter_that_says_nothing_holds_a_name() -> None:
    assert Parameter.declared("name", {"type": "string"}).max_words is None
