"""Tests for the rule route (T1.12).

The acceptance criteria are `F2-speech-to-text.md` §11's command table and
`03-command-pipeline.md` §1 stage 5: a match at confidence 0.85 or more goes
straight to the tool with no AI call, and everything else goes to the brain.

The phrases here are the ones the F6 and F7 plugins will declare when they are
built (T1.21 to T1.23). They are written out in this file rather than imported
because the plugins do not exist yet, and because a routing test that shared a
phrase list with the thing it tests would only prove the list is spelled
consistently.
"""

from __future__ import annotations

import pytest

from scout.router import (
    CONFIDENCE_FLOOR,
    Decision,
    Rule,
    RuleError,
    RuleRouter,
    rules_from_manifest,
)

APPS = {
    "id": "apps",
    "tools": [
        {
            "name": "open_app",
            "risk_tier": 0,
            "phrases": ["open {name}", "launch {name}", "{name} kholo", "{name} khol do"],
            "params": {"name": {"type": "string", "maxLength": 100}},
        }
    ],
}

SEARCH = {
    "id": "search",
    "tools": [
        {
            "name": "web_search",
            "risk_tier": 0,
            "phrases": ["search for {query}", "google {query}", "{query} search karo"],
            "params": {"query": {"type": "string", "maxLength": 500, "maxWords": 12}},
        },
        {
            "name": "youtube_search",
            "risk_tier": 0,
            "phrases": [
                "play {query} on youtube",
                "youtube pe {query} chalao",
                "{query} chala do youtube pe",
            ],
            "params": {"query": {"type": "string", "maxLength": 500, "maxWords": 12}},
        },
    ],
}

SYSTEM = {
    "id": "system",
    "tools": [
        {
            "name": "set_volume",
            "risk_tier": 1,
            "phrases": [
                "set volume to {percent}",
                "volume {percent} kar do",
                "set the volume to {percent}",
            ],
            "params": {"percent": {"type": "integer"}},
        },
        {
            "name": "lock_screen",
            "risk_tier": 1,
            "phrases": ["lock the screen", "lock my computer"],
        },
        {
            "name": "shutdown",
            "risk_tier": 3,
            "phrases": ["shut down the computer", "shut down my computer"],
        },
    ],
}


@pytest.fixture
def router() -> RuleRouter:
    rules: list[Rule] = []
    for manifest in (APPS, SEARCH, SYSTEM):
        rules.extend(rules_from_manifest(manifest))
    return RuleRouter(rules)


# F2 §11, the rows that name a tool


@pytest.mark.parametrize(
    ("text", "tool", "arguments"),
    [
        ("open chrome", "open_app", {"name": "chrome"}),
        ("set volume to thirty", "set_volume", {"percent": 30}),
        ("search for python decorators", "web_search", {"query": "python decorators"}),
        ("play music on youtube", "youtube_search", {"query": "music"}),
        ("chrome kholo", "open_app", {"name": "chrome"}),
        ("volume thirty kar do", "set_volume", {"percent": 30}),
        ("gaana chala do youtube pe", "youtube_search", {"query": "gaana"}),
    ],
)
def test_the_evaluation_commands_route_to_their_tools(
    router: RuleRouter, text: str, tool: str, arguments: dict[str, object]
) -> None:
    """`F2-speech-to-text.md` §11, every row with an expected tool call."""
    decision = router.route(text)

    assert decision.route == "rule", decision.reason
    assert decision.tool == tool
    assert decision.arguments == arguments
    assert decision.confidence >= CONFIDENCE_FLOOR


@pytest.mark.parametrize(
    "text",
    [
        "mujhe python decorators samjhao",
        "kal ka kaam kya tha",
    ],
)
def test_the_evaluation_commands_that_belong_to_the_brain_go_there(
    router: RuleRouter, text: str
) -> None:
    """The other half of §11: these two must not be routed."""
    decision = router.route(text)

    assert decision.route == "llm", f"routed to {decision.intent}"


# The floor


def test_a_match_under_the_floor_goes_to_the_brain(router: RuleRouter) -> None:
    decision = router.route("could you maybe open chrome for me now please")

    assert decision.route == "llm"
    assert decision.runner_up == "apps.open_app", "the near miss should still be recorded"


def test_the_floor_is_the_number_the_spec_gives() -> None:
    assert CONFIDENCE_FLOOR == 0.85


def test_a_misheard_word_still_matches(router: RuleRouter) -> None:
    """Transcription is imperfect and the router is the first thing to see it.
    "volyum" is a mishearing of "volume", not a different command."""
    decision = router.route("set volyum to forty")

    assert decision.route == "rule"
    assert decision.arguments == {"percent": 40}


def test_a_different_word_does_not_match(router: RuleRouter) -> None:
    """The other side of that: fuzzy matching that accepts anything is a
    router that routes everything."""
    assert router.route("set value to forty").route == "llm"


# Words nobody accounted for


def test_a_command_buried_in_a_longer_sentence_is_not_routed(router: RuleRouter) -> None:
    """The safety-relevant case.

    Without a penalty for unaccounted-for words, a short phrase matches the
    start of any sentence at full confidence, and a tool runs because its name
    was buried in a longer request.
    """
    decision = router.route("lock the screen and then delete all my files")

    assert decision.route == "llm", f"routed to {decision.intent}"


def test_a_phrase_ending_in_a_slot_no_longer_swallows_the_rest(router: RuleRouter) -> None:
    """T2.35. This used to route, with `name` set to the whole sentence.

    "open {name}" has nothing after the slot, so the slot took every word to the
    end and left nothing for the unaccounted-for-words penalty to charge for. A
    slot is now a name -- four words unless the tool says otherwise -- and the
    words past that are charged like any other word nobody accounted for, so a
    compound sentence falls below the floor and reaches the brain, which is the
    only thing that actually understands one.
    """
    decision = router.route("open chrome and then delete all my files")

    assert decision.route == "llm"
    assert decision.runner_up == "apps.open_app", "still a near miss, and still recorded"


# A slot holds a name, not a sentence (T2.35)


@pytest.mark.parametrize(
    "said",
    [
        # The command this rule was written for: it matched `open {name}` at
        # confidence 1.0, with the whole sentence as the application name.
        "open the site where I practise coding problems",
        "woh site kholo jahan main coding practice karta hoon",
        # Pointing at something instead of naming it. Both of these are in the
        # golden set, in both languages, and both rows say the turn has to ask.
        "open it",
        "wo khol do",
        "open that",
        # A description with no clause word in it is caught by length alone.
        "open the thing I use for my college email",
    ],
)
def test_a_described_thing_goes_to_the_brain(router: RuleRouter, said: str) -> None:
    """Describing is not naming, and only the brain can turn one into the other.

    Which is the whole point: the rule route answering confidently with the
    wrong application is worse than the brain taking a second and asking.
    """
    assert router.route(said).route == "llm"


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("open chrome", "chrome"),
        ("open visual studio code", "visual studio code"),
        ("launch microsoft word", "microsoft word"),
    ],
)
def test_a_real_name_still_routes(router: RuleRouter, said: str, expected: str) -> None:
    """Four words of name, which covers what applications are actually called."""
    decision = router.route(said)

    assert decision.route == "rule"
    assert decision.arguments == {"name": expected}


def test_a_phrase_slot_may_hold_the_words_a_name_may_not(router: RuleRouter) -> None:
    """`maxWords` is the tool saying this slot holds a phrase. A song is a
    phrase, and half the songs ever written would be refused by a rule about
    clauses."""
    decision = router.route("play where is my mind on youtube")

    assert decision.route == "rule"
    assert decision.arguments == {"query": "where is my mind"}


def test_a_number_slot_that_is_handed_a_sentence_does_not_match(router: RuleRouter) -> None:
    """Five words is not a number however it is scored, so this is a refusal
    rather than a penalty: the brain can ask what level was meant."""
    assert router.route("set the volume to whatever you think is reasonable").route == "llm"


def test_a_risky_phrase_may_not_end_in_a_slot() -> None:
    """The half of that which would matter, refused when the rule is built.

    A plugin cannot declare "delete {path}" for a T3 tool, because the slot
    would take the rest of the sentence and the Guard would then confirm an
    argument the user never said.
    """
    with pytest.raises(RuleError, match="ends in a slot"):
        Rule(
            plugin="files",
            tool="delete",
            phrase="delete {path}",
            risk_tier=3,
            params={"path": {"type": "string"}},
        )

    assert (
        Rule(
            plugin="files",
            tool="delete",
            phrase="delete {path} permanently",
            risk_tier=3,
            params={"path": {"type": "string"}},
        ).intent
        == "files.delete"
    )


def test_a_number_slot_does_not_take_a_sentence(router: RuleRouter) -> None:
    """`percent` is "thirty" or "forty five", never nine words of opinion."""
    assert router.route("set volume to whatever you think is reasonable").route == "llm"


def test_one_polite_word_does_not_break_a_command(router: RuleRouter) -> None:
    """It still has to work for people who say please."""
    assert router.route("please open chrome").route == "rule"


def test_a_slot_takes_the_words_it_should(router: RuleRouter) -> None:
    """ "search for X" where X is long is still that command: the words are
    inside the slot, not outside it."""
    decision = router.route("search for how to pin a dependency in python")

    assert decision.route == "rule"
    assert decision.arguments == {"query": "how to pin a dependency in python"}


# Ambiguity


def test_two_rules_that_are_too_close_go_to_the_brain() -> None:
    """Picking the higher of two near-identical scores is picking by load
    order. The brain can ask which was meant."""
    router = RuleRouter(
        [
            Rule(plugin="a", tool="first", phrase="open the file"),
            Rule(plugin="b", tool="second", phrase="open the files"),
        ]
    )

    decision = router.route("open the file")

    assert decision.route == "llm"
    assert "too close" in decision.reason


def test_two_phrases_for_the_same_tool_are_not_a_tie() -> None:
    """A tool with an English and a Hinglish phrase for the same command is
    the normal case, not an ambiguity."""
    router = RuleRouter(rules_from_manifest(APPS))

    assert router.route("chrome kholo").route == "rule"


# Nothing at all


@pytest.mark.parametrize("text", ["", "   ", "uh", "mmm hmm"])
def test_nothing_useful_goes_to_the_brain(router: RuleRouter, text: str) -> None:
    assert router.route(text).route == "llm"


def test_the_router_never_raises_on_strange_input(router: RuleRouter) -> None:
    """A transcript is user content (F2 §6). Anything it does not understand
    is a brain-route decision, never an exception."""
    for text in ["{query}", "}{", "🙂", "a" * 5000, "open open open open"]:
        assert router.route(text).route in {"rule", "llm"}


# What gets recorded


def test_a_decision_logs_what_it_decided_and_not_what_was_said(router: RuleRouter) -> None:
    """`04-security-privacy.md` §7: an INFO line carries the event and the
    outcome, never the transcript or the arguments."""
    decision = router.route("search for my home address")

    fields = decision.as_log_fields()

    assert fields["route"] == "rule"
    assert fields["intent"] == "search.web_search"
    assert "my home address" not in str(fields)
    assert "arguments" not in fields


def test_the_decision_carries_what_the_guard_needs(router: RuleRouter) -> None:
    decision = router.route("lock the screen")

    assert decision.plugin == "system"
    assert decision.tool == "lock_screen"
    assert decision.risk_tier == 1


def test_a_routed_decision_is_not_permission_to_run(router: RuleRouter) -> None:
    """Stage 7 applies to the rule route too: a T3 command is routed, and the
    Guard is what stops it. The router's job is to say which tool was meant."""
    decision = router.route("shut down the computer")

    assert decision.route == "rule"
    assert decision.risk_tier == 3


def test_an_unroutable_command_says_why(router: RuleRouter) -> None:
    assert router.route("what is the capital of france").reason == "no phrase matched"


def test_decisions_are_frozen(router: RuleRouter) -> None:
    """The pipeline passes this to the Guard and the log; neither may edit it."""
    decision = router.route("open chrome")

    with pytest.raises(AttributeError):
        decision.confidence = 1.0  # type: ignore[misc]


def test_an_empty_router_routes_nothing() -> None:
    """With no plugins loaded there are no phrases, and every command is the
    brain's. Uninstalling a plugin takes its commands away with it."""
    assert RuleRouter([]).route("open chrome") == Decision(route="llm", reason="no phrase matched")


# --- Fixed arguments and a changing rule set (T2.3) --------------------------


def test_a_phrase_can_carry_an_argument_the_words_do_not_contain() -> None:
    """A workspace mode's trigger phrase. Nothing in "padhai mode" says
    "study", so the rule carries the name rather than capturing it."""
    rule = Rule(
        plugin="modes",
        tool="start_mode",
        phrase="padhai mode",
        risk_tier=1,
        params={"name": {"type": "string"}},
        arguments={"name": "study"},
    )

    decision = RuleRouter([rule]).route("padhai mode")

    assert decision.route == "rule"
    assert decision.arguments == {"name": "study"}


def test_what_the_user_said_wins_over_what_the_phrase_carries() -> None:
    """A captured slot is the user's word for it; the carried argument is only
    there for the words that cannot say it."""
    rule = Rule(
        plugin="apps",
        tool="open_app",
        phrase="open {name} please",
        params={"name": {"type": "string"}},
        arguments={"name": "notepad"},
    )

    assert RuleRouter([rule]).route("open chrome please").arguments == {"name": "chrome"}


def test_the_rule_set_can_be_replaced_without_a_new_router() -> None:
    """A mode the user edits changes the phrases; the pipeline holds the
    router, so the router has to be able to take a new set."""
    router = RuleRouter([])
    assert router.route("padhai mode").route == "llm"

    router.replace(
        [
            Rule(
                plugin="modes",
                tool="start_mode",
                phrase="padhai mode",
                risk_tier=1,
                params={"name": {"type": "string"}},
                arguments={"name": "study"},
            )
        ]
    )

    assert router.route("padhai mode").route == "rule"
    assert len(router.rules) == 1


# --- A wording beats a template (T2.42) --------------------------------------


def a_tie_router() -> RuleRouter:
    """Two plugins that both answer to "start work mode": one wrote the words,
    the other has a slot wide enough to swallow them."""
    return RuleRouter(
        [
            Rule(
                plugin="apps",
                tool="open_app",
                phrase="start {name}",
                params={"name": {"type": "string"}},
            ),
            Rule(
                plugin="modes",
                tool="start_mode",
                phrase="start work mode",
                risk_tier=1,
                params={"name": {"type": "string"}},
                arguments={"name": "work"},
            ),
        ]
    )


def test_the_written_wording_wins_over_the_template() -> None:
    """Both score 1.0: the slot leaves no word unaccounted for, so nothing in
    the scoring can separate them. What separates them is that one phrase was
    written for exactly these words."""
    decision = a_tie_router().route("start work mode")

    assert decision.route == "rule"
    assert decision.intent == "modes.start_mode"
    assert decision.arguments == {"name": "work"}


def test_two_templates_at_the_same_score_are_still_a_tie() -> None:
    """The rule is narrow on purpose: fewer slots, not "the first one".
    Two phrases of the same shape go to the brain, as they always did."""
    router = RuleRouter(
        [
            Rule(
                plugin="apps",
                tool="open_app",
                phrase="open {name}",
                params={"name": {"type": "string"}},
            ),
            Rule(
                plugin="web",
                tool="open_url",
                phrase="open {url}",
                params={"url": {"type": "string"}},
            ),
        ]
    )

    decision = router.route("open chrome")

    assert decision.route == "llm"
    assert "too close" in decision.reason


def test_a_slot_only_used_in_an_argument_does_not_reach_the_tool() -> None:
    """`web_search` takes a query and knows nothing about a city."""
    router = RuleRouter(
        [
            Rule(
                plugin="web",
                tool="web_search",
                phrase="{city} ka weather batao",
                params={"query": {"type": "string"}},
                arguments={"query": "{city} weather"},
            )
        ]
    )

    decision = router.route("pune ka weather batao")

    assert decision.arguments == {"query": "pune weather"}
