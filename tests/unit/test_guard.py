"""Tests for the Guard (T1.14, T1.15).

ADR 0004's tier table and the untrusted-content rule are the acceptance
criteria. The cases worth reading are the refusals: a Guard that allows the
right things and also allows the wrong ones passes every happy-path test ever
written.
"""

from __future__ import annotations

import pytest

from scout.guard import (
    Confirmation,
    Guard,
    Outcome,
    Provenance,
    Source,
    Tier,
    ToolCall,
    spoken_yes,
)
from scout.sdk import Capabilities, context_for

VOLUME_PARAMS = {"percent": {"type": "integer", "minimum": 0, "maximum": 100}}


@pytest.fixture
def guard() -> Guard:
    guard = Guard()
    guard.grant("system", frozenset({"system.audio", "system.power"}))
    guard.grant("apps", frozenset({"apps.launch"}))
    return guard


def volume_call(percent: int = 30) -> ToolCall:
    return ToolCall(
        plugin="system",
        tool="set_volume",
        arguments={"percent": percent},
        tier=Tier.REVERSIBLE,
        permissions=("system.audio",),
        params=VOLUME_PARAMS,
    )


def shutdown_call() -> ToolCall:
    return ToolCall(
        plugin="system",
        tool="shutdown",
        arguments={"delay_seconds": 0},
        tier=Tier.DESTRUCTIVE,
        permissions=("system.power",),
        params={"delay_seconds": {"type": "integer", "minimum": 0, "maximum": 60}},
    )


# The tier table, ADR 0004


def test_a_read_only_tool_runs(guard: Guard) -> None:
    call = ToolCall(plugin="apps", tool="list", arguments={}, tier=Tier.READ)

    assert guard.check(call).outcome is Outcome.ALLOWED


def test_a_reversible_tool_runs(guard: Guard) -> None:
    verdict = guard.check(volume_call())

    assert verdict.allowed
    assert verdict.confirmation is Confirmation.NONE


def test_a_sensitive_tool_needs_a_yes_or_a_click(guard: Guard) -> None:
    call = ToolCall(
        plugin="apps",
        tool="send",
        arguments={},
        tier=Tier.SENSITIVE,
        permissions=("apps.launch",),
    )

    verdict = guard.check(call)

    assert verdict.needs_confirmation
    assert verdict.confirmation is Confirmation.VOICE_OR_CLICK


def test_a_destructive_tool_needs_a_click_not_a_voice(guard: Guard) -> None:
    """`04-security-privacy.md` §3 lists "someone else in the room" as a
    threat: a voice in a room is not proof of whose room it is."""
    verdict = guard.check(shutdown_call())

    assert verdict.needs_confirmation
    assert verdict.confirmation is Confirmation.CLICK_OR_TYPED


def test_a_forbidden_tool_is_refused(guard: Guard) -> None:
    call = ToolCall(
        plugin="system",
        tool="format_disk",
        arguments={},
        tier=Tier.FORBIDDEN,
        permissions=("system.power",),
    )

    verdict = guard.check(call)

    assert verdict.outcome is Outcome.REFUSED
    assert "never allowed" in verdict.reason


# Permissions


def test_a_tool_without_its_permission_is_refused(guard: Guard) -> None:
    """A missing scope is a refusal, not a prompt. The user granting it at
    install time is what makes the tool available at all; asking again here
    would be asking under pressure, mid-command."""
    call = ToolCall(
        plugin="apps",
        tool="set_volume",
        arguments={"percent": 30},
        tier=Tier.REVERSIBLE,
        permissions=("system.audio",),
        params=VOLUME_PARAMS,
    )

    verdict = guard.check(call)

    assert verdict.outcome is Outcome.REFUSED
    assert "was not granted system.audio" in verdict.reason


def test_a_plugin_nobody_approved_has_nothing(guard: Guard) -> None:
    """Absent from the grants is granted nothing, which is the right default
    for a plugin no user ever approved."""
    call = ToolCall(
        plugin="stranger",
        tool="anything",
        arguments={},
        tier=Tier.READ,
        permissions=("apps.launch",),
    )

    assert guard.check(call).outcome is Outcome.REFUSED


def test_a_refusal_lists_every_missing_permission(guard: Guard) -> None:
    call = ToolCall(
        plugin="apps",
        tool="screenshot",
        arguments={},
        tier=Tier.READ,
        permissions=("screen.capture", "clipboard.write"),
    )

    verdict = guard.check(call)

    assert verdict.problems == ("clipboard.write", "screen.capture")


def test_plugins_cannot_grant_themselves_permissions(guard: Guard) -> None:
    """ADR 0004: "plugins cannot change Guard settings". `grant` is reachable
    only from the plugin host, and a plugin never holds the Guard — this test
    records the intent so that a future refactor that hands `ctx` a Guard has
    to delete a test that says why not."""

    ctx = context_for("apps", ["apps.launch"], Capabilities())

    assert not hasattr(ctx, "guard")
    assert not hasattr(ctx, "grant")


# Arguments, before any question is put to the user


def test_arguments_are_checked_before_the_user_is_asked(guard: Guard) -> None:
    """A confirmation shows the arguments, so arguments nobody validated make
    the confirmation itself misleading."""
    call = ToolCall(
        plugin="system",
        tool="shutdown",
        arguments={"delay_seconds": 9999},
        tier=Tier.DESTRUCTIVE,
        permissions=("system.power",),
        params={"delay_seconds": {"type": "integer", "minimum": 0, "maximum": 60}},
    )

    verdict = guard.check(call)

    assert verdict.outcome is Outcome.REFUSED, "a bad argument must not reach a confirmation"
    assert any("over the maximum" in problem for problem in verdict.problems)


def test_an_invented_argument_is_refused(guard: Guard) -> None:
    """What an LLM adding a parameter looks like."""
    call = ToolCall(
        plugin="system",
        tool="set_volume",
        arguments={"percent": 30, "mute_others": True},
        tier=Tier.REVERSIBLE,
        permissions=("system.audio",),
        params=VOLUME_PARAMS,
    )

    assert guard.check(call).outcome is Outcome.REFUSED


def test_a_tool_declaring_no_parameters_takes_none(guard: Guard) -> None:
    call = ToolCall(
        plugin="system",
        tool="lock_screen",
        arguments={"now": True},
        tier=Tier.REVERSIBLE,
        permissions=("system.power",),
    )

    assert guard.check(call).outcome is Outcome.REFUSED


# The untrusted-content rule (T1.15)


def test_untrusted_content_makes_a_sensitive_action_need_a_click(guard: Guard) -> None:
    """ADR 0004: any T2+ action in a turn that involved untrusted content
    always needs confirmation, even where it would otherwise run."""
    turn = Provenance()
    turn.saw(Source.WEB)
    call = ToolCall(
        plugin="apps",
        tool="send",
        arguments={},
        tier=Tier.SENSITIVE,
        permissions=("apps.launch",),
    )

    verdict = guard.check(call, turn)

    assert verdict.needs_confirmation
    assert verdict.confirmation is Confirmation.CLICK_OR_TYPED, "a voice yes is not enough here"
    assert verdict.untrusted_turn
    assert "web" in verdict.reason


def test_untrusted_content_does_not_touch_a_reversible_action(guard: Guard) -> None:
    """The rule is T2 and above. Making every action need a click after a web
    page teaches people to click without reading."""
    turn = Provenance()
    turn.saw(Source.WEB)

    verdict = guard.check(volume_call(), turn)

    assert verdict.allowed
    assert verdict.untrusted_turn, "still recorded, even though it changed nothing"


def test_untrusted_content_cannot_allow_what_was_refused(guard: Guard) -> None:
    """The rule only ever adds confirmation. A version that could lower a bar
    would make reading a web page into a permission."""
    turn = Provenance()
    turn.saw(Source.CLIPBOARD)
    call = ToolCall(
        plugin="stranger",
        tool="send",
        arguments={},
        tier=Tier.SENSITIVE,
        permissions=("apps.launch",),
    )

    assert guard.check(call, turn).outcome is Outcome.REFUSED


def test_a_forbidden_tool_stays_forbidden_in_a_trusted_turn(guard: Guard) -> None:
    call = ToolCall(
        plugin="system",
        tool="never",
        arguments={},
        tier=Tier.FORBIDDEN,
        permissions=("system.power",),
    )

    assert guard.check(call, Provenance()).outcome is Outcome.REFUSED


@pytest.mark.parametrize(
    "source", [Source.SCREEN, Source.CLIPBOARD, Source.WEB, Source.FILE, Source.TOOL]
)
def test_every_untrusted_source_counts(guard: Guard, source: Source) -> None:
    turn = Provenance()
    turn.saw(source)
    call = ToolCall(
        plugin="apps", tool="send", arguments={}, tier=Tier.SENSITIVE, permissions=("apps.launch",)
    )

    assert guard.check(call, turn).confirmation is Confirmation.CLICK_OR_TYPED


def test_what_the_user_said_is_not_untrusted_content(guard: Guard) -> None:
    """F2 §6: a transcript is user content. Marking the user's own request
    untrusted would mean every turn needs confirmation."""
    turn = Provenance()
    turn.saw(Source.USER)

    assert not turn.untrusted
    assert guard.check(volume_call(), turn).allowed


def test_a_turn_cannot_become_trusted_again() -> None:
    """The untrusted content is what would ask for it."""
    turn = Provenance()
    turn.saw(Source.FILE)

    with pytest.raises(NotImplementedError, match="stays untrusted"):
        turn.clear()


def test_a_tool_result_is_untrusted() -> None:
    """Not in ADR 0004's list, and here deliberately: `screen.read` returning
    the text of a window is the screen arriving by another route."""
    turn = Provenance()
    turn.saw(Source.TOOL)

    assert turn.untrusted


# A spoken yes


@pytest.mark.parametrize("answer", ["yes", "Yes.", "haan", "theek hai", "go ahead", "OK"])
def test_a_yes_is_a_yes(answer: str) -> None:
    assert spoken_yes(answer)


@pytest.mark.parametrize(
    "answer",
    [
        "no",
        "nahi",
        "yes but not the second one",
        "I did not say yes",
        "wait",
        "",
        "yesterday",
    ],
)
def test_anything_that_is_not_plainly_a_yes_is_a_no(answer: str) -> None:
    """Whole answers only. Searching for "yes" inside a sentence is how a
    confirmation gets read out of a refusal."""
    assert not spoken_yes(answer)


# What is written down


def test_a_decision_logs_the_outcome_and_not_the_arguments(guard: Guard) -> None:
    """`04-security-privacy.md` §7. The arguments are where the content is."""
    call = ToolCall(
        plugin="search",
        tool="web_search",
        arguments={"query": "my medical records"},
        tier=Tier.READ,
        params={"query": {"type": "string"}},
    )

    fields = guard.check(call).as_log_fields()

    assert "my medical records" not in str(fields)
    assert fields["risk_tier"] == "T0"
    assert fields["outcome"] == "allowed"


def test_the_confirmation_kind_is_recorded_even_when_none_was_needed(guard: Guard) -> None:
    """`06-data-model.md`: `actions.confirmation`. A T0 call and a clicked T3
    must stay distinguishable in the log forever after."""
    assert guard.check(volume_call()).as_log_fields()["confirmation"] == "none"
    assert guard.check(shutdown_call()).as_log_fields()["confirmation"] == "click_or_typed"


def test_a_verdict_cannot_be_edited(guard: Guard) -> None:
    verdict = guard.check(volume_call())

    with pytest.raises(AttributeError):
        verdict.outcome = Outcome.ALLOWED  # type: ignore[misc]


# --- The workspace-mode ceiling (T2.3) --------------------------------------


def test_nothing_is_narrowed_until_a_mode_says_so(guard: Guard) -> None:
    assert guard.mode is None
    assert guard.allowed_tools is None
    assert guard.check(volume_call()).outcome is Outcome.ALLOWED


def test_a_mode_refuses_a_tool_its_list_leaves_out(guard: Guard) -> None:
    guard.restrict("focus", frozenset({"system.media_key"}))

    verdict = guard.check(volume_call())

    assert verdict.outcome is Outcome.REFUSED
    assert "focus mode does not allow system.set_volume" in verdict.reason


def test_a_mode_allows_the_tools_on_its_list(guard: Guard) -> None:
    guard.restrict("focus", frozenset({"system.set_volume"}))

    assert guard.check(volume_call()).outcome is Outcome.ALLOWED


def test_a_mode_can_never_lock_the_user_out_of_leaving_it(guard: Guard) -> None:
    """`modes` is not subject to the ceiling: a mode nobody can stop by voice
    would make Scout worse than no mode at all."""
    guard.grant("modes", frozenset({"modes"}))
    guard.restrict("focus", frozenset())

    stop = ToolCall(plugin="modes", tool="stop_mode", arguments={}, tier=Tier.REVERSIBLE)

    assert guard.check(stop).outcome is Outcome.ALLOWED


def test_a_mode_cannot_grant_what_the_tier_refuses(guard: Guard) -> None:
    """The ceiling only ever takes away. A T3 on the list is still a T3, and a
    T4 on the list is still refused."""
    guard.restrict("focus", frozenset({"system.shutdown", "system.set_volume"}))

    assert guard.check(shutdown_call()).confirmation is Confirmation.CLICK_OR_TYPED


def test_a_mode_cannot_grant_a_permission_the_plugin_never_declared(guard: Guard) -> None:
    unpermitted = ToolCall(
        plugin="web",
        tool="open_url",
        arguments={"url": "https://example.com"},
        tier=Tier.READ,
        permissions=("browser.open",),
    )
    guard.restrict("focus", frozenset({"web.open_url"}))

    verdict = guard.check(unpermitted)

    assert verdict.outcome is Outcome.REFUSED
    assert "browser.open" in verdict.reason


def test_stopping_the_mode_gives_every_tool_back(guard: Guard) -> None:
    guard.restrict("focus", frozenset())
    guard.restrict(None, None)

    assert guard.check(volume_call()).outcome is Outcome.ALLOWED
