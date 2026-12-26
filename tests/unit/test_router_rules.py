"""Tests for rules and the phrases they come from (T1.12)."""

from __future__ import annotations

import pytest

from scout.router import Rule, RuleError, rules_from_manifest, tokenise

#: The manifest from `02-architecture.md`, as written there.
YOUTUBE = {
    "id": "youtube",
    "name": "YouTube",
    "tools": [
        {
            "name": "play",
            "description": "Search YouTube and play the top result",
            "risk_tier": 0,
            "undoable": False,
            "phrases": ["play {query} on youtube", "youtube pe {query} chalao"],
            "params": {"query": {"type": "string", "maxLength": 200}},
        }
    ],
}


def test_the_manifest_in_the_architecture_spec_parses() -> None:
    """The one worked example there is, so it is the one that must work."""
    rules = rules_from_manifest(YOUTUBE)

    assert [rule.phrase for rule in rules] == [
        "play {query} on youtube",
        "youtube pe {query} chalao",
    ]
    assert {rule.intent for rule in rules} == {"youtube.play"}
    assert rules[0].risk_tier == 0


def test_both_languages_are_phrases_for_the_same_tool() -> None:
    """Not a translation step and not a setting: two phrases, one tool."""
    rules = rules_from_manifest(YOUTUBE)

    assert len({rule.tool for rule in rules}) == 1


def test_slots_are_found_with_their_positions() -> None:
    rule = Rule(plugin="youtube", tool="play", phrase="play {query} on youtube")

    assert rule.tokens == ("play", "{query}", "on", "youtube")
    assert [(slot.name, slot.position) for slot in rule.slots] == [("query", 1)]
    assert rule.literal_tokens == ("play", "on", "youtube")


def test_the_risk_tier_travels_with_the_rule() -> None:
    """The Guard checks the tier the manifest declared, not one the router
    worked out from the tool's name."""
    rules = rules_from_manifest(
        {"id": "system", "tools": [{"name": "shutdown", "risk_tier": 3, "phrases": ["shut down"]}]}
    )

    assert rules[0].risk_tier == 3


def test_a_phrase_of_only_slots_is_refused() -> None:
    """It would match every sentence ever spoken."""
    with pytest.raises(RuleError, match="only slots"):
        Rule(plugin="p", tool="t", phrase="{query}")


def test_a_phrase_filling_a_parameter_the_tool_does_not_take_is_refused() -> None:
    """Caught when the plugin loads rather than when the tool is called with an
    argument it never declared."""
    with pytest.raises(RuleError, match="which play does not take"):
        Rule(
            plugin="youtube",
            tool="play",
            phrase="play {song} on youtube",
            params={"query": {"type": "string"}},
        )


def test_a_manifest_without_an_id_is_refused() -> None:
    with pytest.raises(RuleError, match="needs an id"):
        rules_from_manifest({"tools": []})


def test_a_tool_without_a_name_is_refused() -> None:
    with pytest.raises(RuleError, match="has no name"):
        rules_from_manifest({"id": "p", "tools": [{"phrases": ["do it"]}]})


def test_a_plugin_with_no_phrases_is_not_an_error() -> None:
    """A tool only the brain calls is a normal thing to ship."""
    assert rules_from_manifest({"id": "p", "tools": [{"name": "t"}]}) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Open Chrome", ["open", "chrome"]),
        ("what's the time", ["what's", "the", "time"]),
        ("what\u2019s the time", ["what\u2019s", "the", "time"]),
        ("set volume to 30!", ["set", "volume", "to", "30"]),
        ("  ", []),
        ("chrome kholo, please.", ["chrome", "kholo", "please"]),
    ],
)
def test_tokenising(text: str, expected: list[str]) -> None:
    assert tokenise(text) == expected


def test_an_apostrophe_keeps_its_word_together() -> None:
    """Split into "what" and "s", the phrase "what's the time" would match
    sentences about anything at all."""
    assert tokenise("what's") == ["what's"]


# --- Phrases that carry their own arguments (T2.42) ---------------------------


def test_a_phrase_table_carries_its_argument() -> None:
    """ "next song" is `media_key` with `key = "next"`, and there is nowhere in
    those two words for the key to be read from."""
    rules = rules_from_manifest(
        {
            "id": "system",
            "tools": [
                {
                    "name": "media_key",
                    "risk_tier": 1,
                    "params": {"key": {"type": "string"}},
                    "phrases": [{"say": "next song", "args": {"key": "next"}}],
                }
            ],
        }
    )

    assert [rule.phrase for rule in rules] == ["next song"]
    assert rules[0].arguments == {"key": "next"}


def test_both_phrase_forms_live_in_one_list() -> None:
    rules = rules_from_manifest(
        {
            "id": "system",
            "tools": [
                {
                    "name": "media_key",
                    "risk_tier": 1,
                    "params": {"key": {"type": "string"}},
                    "phrases": ["pause", {"say": "next song", "args": {"key": "next"}}],
                }
            ],
        }
    )

    assert [(rule.phrase, rule.arguments) for rule in rules] == [
        ("pause", {}),
        ("next song", {"key": "next"}),
    ]


def test_a_phrase_table_with_no_wording_is_refused() -> None:
    with pytest.raises(RuleError, match="no `say`"):
        rules_from_manifest(
            {"id": "p", "tools": [{"name": "t", "phrases": [{"args": {"key": "next"}}]}]}
        )


def test_a_phrase_that_is_neither_a_wording_nor_a_table_is_refused() -> None:
    with pytest.raises(RuleError, match="neither"):
        rules_from_manifest({"id": "p", "tools": [{"name": "t", "phrases": [12]}]})


def test_an_args_that_is_not_a_table_is_refused() -> None:
    with pytest.raises(RuleError, match="not a table"):
        rules_from_manifest(
            {"id": "p", "tools": [{"name": "t", "phrases": [{"say": "do it", "args": "next"}]}]}
        )


def test_a_slot_used_only_in_an_argument_is_allowed() -> None:
    """ "{city} ka weather batao" searches for "pune weather": the city is
    captured to be put in the query, and `web_search` never takes a city."""
    rules = rules_from_manifest(
        {
            "id": "web",
            "tools": [
                {
                    "name": "web_search",
                    "params": {"query": {"type": "string"}},
                    "phrases": [
                        {"say": "{city} ka weather batao", "args": {"query": "{city} weather"}}
                    ],
                }
            ],
        }
    )

    assert rules[0].template_slots == frozenset({"city"})


def test_an_argument_built_from_a_slot_the_phrase_lacks_is_refused() -> None:
    """It could only ever produce the template itself as the argument."""
    with pytest.raises(RuleError, match="which it does not capture"):
        rules_from_manifest(
            {
                "id": "web",
                "tools": [
                    {
                        "name": "web_search",
                        "params": {"query": {"type": "string"}},
                        "phrases": [{"say": "weather batao", "args": {"query": "{city} weather"}}],
                    }
                ],
            }
        )
