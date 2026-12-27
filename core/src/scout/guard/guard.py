"""The Guard: the one thing on the path of every tool call (T1.14, T1.15).

`02-architecture.md` §2: "Guard is on the path of every tool call, from the
rule route as well as the brain route." `03-command-pipeline.md` stage 7: every
tool call is checked for plugin permission, risk tier and untrusted content.

The order of the checks is deliberate, and it is the part to review:

1. **Does this plugin have the permission?** A missing scope is a refusal, not
   a confirmation. The user granting permission at install time is what makes
   the tool available at all; a prompt here would be asking them to grant it
   again, under pressure, in the middle of something.
2. **Do the arguments fit the schema?** (T1.16.) Before any question is put to
   the user, because a confirmation shows the arguments, and showing arguments
   nobody validated is how a confirmation becomes misleading.
3. **Is the tool forbidden?** T4 is refused whatever else is true.
4. **What does the tier require?** T0 and T1 run; T2 and T3 are held for the
   user.
5. **Has this turn seen untrusted content?** If so, T2 and above always need
   confirmation, even where step 4 would have let them run -- and so does a
   tool of any tier that reaches outside Scout (ADR 0010).

Steps are never skipped and never reordered by a caller: `check` takes the
whole call and returns a verdict. There is no "allow this one" argument,
because every such argument eventually gets passed by something.

A workspace mode adds a sixth question, asked first: **is this tool in the
active mode's list?** (T2.3.) It can only ever take tools away — a mode cannot
grant a permission, lower a tier or allow a T4 — which is why it is a
restriction rather than a second source of authority.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from scout.guard.decision import Outcome, Verdict
from scout.guard.tiers import CONFIRMATION_FOR, SPOKEN_YES, Confirmation, Tier
from scout.guard.untrusted import Provenance
from scout.log import get_logger
from scout.sdk.schema import SchemaError, ValidationError, validate_arguments

__all__ = ["MODES_PLUGIN", "Guard", "ToolCall", "spoken_yes", "typed_yes"]

log = get_logger(__name__)

MODES_PLUGIN: Final = "modes"
"""The plugin a mode's own tools live in, which no ceiling may exclude."""


@dataclass(frozen=True, slots=True)
class ToolCall:
    """One proposed call, from either route.

    Args:
        plugin: Which plugin declared the tool.
        tool: The tool's name.
        arguments: What the router matched or the brain asked for.
        tier: The tier the manifest declared.
        permissions: The scopes this call needs, from the manifest.
        params: The tool's declared parameters, for the schema check.
        refuse_when_untrusted: Whether a turn holding untrusted content may
            not use this tool at all (F5 §6).
        instead: What to offer the user when that refusal fires.
        outside_effect: Whether it sends something out or starts something, so
            that it is asked about in an untrusted turn (ADR 0010).
    """

    plugin: str
    tool: str
    arguments: dict[str, Any]
    tier: Tier
    permissions: tuple[str, ...] = ()
    params: dict[str, Any] | None = None
    refuse_when_untrusted: bool = False
    instead: str | None = None
    outside_effect: bool = False

    @property
    def intent(self) -> str:
        return f"{self.plugin}.{self.tool}"


WHY_IT_ASKS: Final[Mapping[Confirmation, str]] = {
    Confirmation.VOICE_OR_CLICK: "Scout always asks before it does something like this.",
    Confirmation.CLICK_OR_TYPED: (
        "Scout takes only a click or a typed yes for something that cannot be undone."
    ),
}
"""Under the question, for the user to read. The log has the tier."""


class Guard:
    """Checks every tool call before it runs.

    Args:
        granted: What each plugin was granted at install time, by plugin id.
            A plugin absent from this mapping has been granted nothing, which
            is the right default for a plugin nobody approved.
    """

    def __init__(self, granted: dict[str, frozenset[str]] | None = None) -> None:
        self._granted = dict(granted or {})
        self._allowed_tools: frozenset[str] | None = None
        self._mode: str | None = None

    @property
    def mode(self) -> str | None:
        """The active workspace mode, or None when there is none."""
        return self._mode

    @property
    def allowed_tools(self) -> frozenset[str] | None:
        """The active mode's ceiling as `plugin.tool` names; None means no ceiling."""
        return self._allowed_tools

    def restrict(self, mode: str | None, allowed_tools: frozenset[str] | None) -> None:
        """Narrow the tools that may be called, for as long as a mode is active.

        Args:
            mode: The mode's name, for the log and the refusal. None clears it.
            allowed_tools: `plugin.tool` names. None means the default set,
                which is every loaded tool -- `06-data-model.md` says
                `allowed_tools_json` null is the default set.

        Only `scout.modes` calls this. A plugin cannot reach it: ADR 0004 --
        "plugins cannot change Guard settings" -- and `modes.start_mode` is a
        tool like any other, so the mode a user starts is itself checked before
        it can narrow anything.
        """
        self._mode = mode
        self._allowed_tools = allowed_tools
        log.info(
            "guard.mode",
            mode=mode,
            allowed=None if allowed_tools is None else len(allowed_tools),
        )

    def grant(self, plugin: str, permissions: frozenset[str]) -> None:
        """Record what the user approved for a plugin.

        Only the plugin host calls this, and only from what the user approved
        in step 4 of the lifecycle in `02-architecture.md` §4. Plugins cannot
        reach it: ADR 0004 — "plugins cannot change Guard settings".
        """
        self._granted[plugin] = permissions

    def check(self, call: ToolCall, provenance: Provenance | None = None) -> Verdict:
        """Decide whether one call may run.

        Never raises. A call that is wrong in some way the Guard did not
        anticipate is refused, because the alternative is an exception
        somewhere up the stack that a caller might handle by continuing.
        """
        turn = provenance or Provenance()
        verdict = self._decide(call, turn)
        log.info("guard.decided", **verdict.as_log_fields())
        return verdict

    def _decide(self, call: ToolCall, turn: Provenance) -> Verdict:
        confirmation = CONFIRMATION_FOR[call.tier]

        refusal = self._refusal(call, turn)
        if refusal is not None:
            return refusal

        if turn.untrusted and (call.tier >= Tier.SENSITIVE or call.outside_effect):
            # The untrusted-content rule. It only ever adds confirmation: a
            # refusal above has already returned, and a T2 that would have
            # needed a voice yes now needs a click. So does a lower tier whose
            # effect is outside Scout (ADR 0010): an address or a search is a
            # way to send what the turn just read.
            return Verdict(
                outcome=Outcome.NEEDS_CONFIRMATION,
                tier=call.tier,
                confirmation=Confirmation.CLICK_OR_TYPED,
                reason=(
                    f"Scout read {', '.join(turn.untrusted_sources)} for this, "
                    "so only a click or a typed yes counts."
                ),
                plugin=call.plugin,
                tool=call.tool,
                untrusted_turn=True,
            )

        if confirmation is not Confirmation.NONE:
            return Verdict(
                outcome=Outcome.NEEDS_CONFIRMATION,
                tier=call.tier,
                confirmation=confirmation,
                reason=WHY_IT_ASKS[confirmation],
                plugin=call.plugin,
                tool=call.tool,
                untrusted_turn=turn.untrusted,
            )

        return Verdict(
            outcome=Outcome.ALLOWED,
            tier=call.tier,
            confirmation=Confirmation.NONE,
            reason=f"{call.tier.label} runs",
            plugin=call.plugin,
            tool=call.tool,
            untrusted_turn=turn.untrusted,
        )

    def _refusal(self, call: ToolCall, turn: Provenance) -> Verdict | None:
        """The four questions whose answer can only be no.

        Kept together and asked before any confirmation, because a call that is
        refused is refused whatever the user would have clicked.
        """
        if not self._mode_allows(call):
            return self._refuse(call, turn, f"{self._mode} mode does not allow {call.intent}")

        missing = self._missing_permissions(call)
        if missing:
            return self._refuse(
                call,
                turn,
                f"{call.plugin} was not granted {', '.join(missing)}",
                problems=missing,
            )

        problems = self._argument_problems(call)
        if problems:
            return self._refuse(
                call,
                turn,
                "the arguments do not fit what the tool declared",
                problems=problems,
            )

        if call.tier is Tier.FORBIDDEN:
            return self._refuse(call, turn, "this tool is T4 and is never allowed")

        if call.refuse_when_untrusted and turn.untrusted:
            # `F5-talk-to-type.md` §6, the rule `type_text`'s T1 rests on: a
            # turn that has read a page, a file, the clipboard or a tool's
            # result "may not use `type_text` at all".
            #
            # This one is a refusal rather than a confirmation on purpose. A
            # panel asking "type this?" shows the user text, and the question
            # they cannot answer from looking at it is who wrote it -- so the
            # click would be consent without knowledge, which is worse than no
            # click at all. The way out is the tool's own `instead` (T2.31).
            why = (
                f"this turn read {', '.join(turn.untrusted_sources)}, "
                f"so I will not let {call.intent} run on it"
            )
            return self._refuse(
                call,
                turn,
                f"{why}. {call.instead}" if call.instead else why,
                as_untrusted=True,
            )

        return None

    def _mode_allows(self, call: ToolCall) -> bool:
        """Whether the active mode's list covers this call.

        The `modes` plugin itself is always allowed. A mode whose list left it
        out could not be stopped, and a mode nobody can leave is not a mode.
        """
        if self._allowed_tools is None:
            return True
        if call.plugin == MODES_PLUGIN:
            return True
        return call.intent in self._allowed_tools

    def _missing_permissions(self, call: ToolCall) -> list[str]:
        granted = self._granted.get(call.plugin, frozenset())
        return sorted(scope for scope in call.permissions if scope not in granted)

    def _argument_problems(self, call: ToolCall) -> list[str]:
        if call.params is None:
            # No declaration to check against. A tool whose parameters nobody
            # declared may only be called with no arguments at all.
            return [] if not call.arguments else ["this tool declares no parameters"]
        try:
            validate_arguments(call.params, call.arguments)
        except ValidationError as error:
            return error.problems
        except SchemaError as error:
            return [str(error)]
        return []

    def _refuse(
        self,
        call: ToolCall,
        turn: Provenance,
        reason: str,
        *,
        problems: list[str] | None = None,
        as_untrusted: bool = False,
    ) -> Verdict:
        return Verdict(
            outcome=Outcome.REFUSED,
            tier=call.tier,
            confirmation=Confirmation.REFUSED,
            reason=reason,
            plugin=call.plugin,
            tool=call.tool,
            untrusted_turn=turn.untrusted,
            problems=tuple(problems or ()),
            refused_as_untrusted=as_untrusted,
        )


def typed_yes(answer: str | None) -> bool:
    """Whether typed text confirms: the word the panel asks for, and only it.

    Narrower than `SPOKEN_YES` on purpose. Speech is heard and has to allow for
    how people talk; a box that says "type yes" has one right answer, and what
    it guards is the tier that cannot be undone.
    """
    return answer is not None and answer.strip().casefold() == "yes"


def spoken_yes(answer: str) -> bool:
    """Whether a spoken answer is a yes.

    Whole answers only. "yes but not the second one" is not a yes, and neither
    is "I did not say yes": searching for the word inside a sentence is how a
    confirmation gets read out of a refusal.
    """
    return answer.strip().strip(".!,").lower() in SPOKEN_YES
