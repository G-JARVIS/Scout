"""What the remote config may say, and what it may not (T3.19)."""

from __future__ import annotations

import json

import pytest

from scout.remote import DEFAULTS, MOST_CHARACTERS, RemoteConfig, read


def said(**fields: object) -> str:
    return json.dumps({"serial": 1, **fields})


def test_with_nothing_to_read_everything_that_shipped_is_on() -> None:
    for nothing in (None, "", "   "):
        config = read(nothing)
        assert config is DEFAULTS
        assert config.allows("suggestions")
        assert config.blocked == {}


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        '"suggestions"',
        '{"serial": "1"}',
        '{"flags": {}}',
        '{"serial": 1, "flags": {"suggestions": "off"}}',
        '{"serial": 1, "disabled_plugins": "files"}',
        '{"serial": 1, "disabled_plugins": [{"id": "../files"}]}',
        json.dumps({"serial": 1, "note": "x" * MOST_CHARACTERS}),
    ],
)
def test_a_file_that_makes_no_sense_changes_nothing(text: str) -> None:
    assert read(text) is DEFAULTS


def test_a_flag_can_turn_a_shipped_feature_off() -> None:
    assert not read(said(flags={"suggestions": False})).allows("suggestions")


def test_a_flag_nobody_here_knows_is_not_kept() -> None:
    """The file is written for every version at once, so a name this one has
    never heard of is ordinary, and does nothing."""
    config = read(said(flags={"suggestions": False, "guard_off": True, "max_tier": False}))

    assert config.flags == {"suggestions": False}


def test_what_it_can_hold_is_only_this() -> None:
    """Not a setting, a tier, a permission, an address or a line of code."""
    assert set(RemoteConfig.model_fields) == {
        "serial",
        "flags",
        "minimum_version",
        "disabled_plugins",
    }


def test_a_plugin_is_blocked_whole_or_by_version() -> None:
    config = read(said(disabled_plugins=[{"id": "files"}, {"id": "web", "versions": ["1.2.0"]}]))

    assert config.blocked == {"files": None, "web": ("1.2.0",)}
