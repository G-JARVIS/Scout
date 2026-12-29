"""Loading plugins and calling their tools (T1.21 to T1.24).

`02-architecture.md` §2 states the two rules this module exists to keep:

> Only **Plugins** touch the PC, and only after the Guard.
> **Guard** is on the path of every tool call, from the rule route as well as
> the brain route.

So there is exactly one function in Scout that calls a plugin's code — `call`,
below — and it asks the Guard first, every time, with no argument that skips
it. A second path to a tool would make the Guard advisory, which is the same as
not having one.

A `Verdict` that needs confirmation is **not** a call: `call` returns it, and
the caller takes it to the user and comes back with `call_confirmed`. The
confirmation is deliberately a separate entry point rather than a flag, because
a flag is something a loop can set.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.abc
import importlib.util
import sys
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from types import CodeType, ModuleType
from typing import Any
from uuid import UUID, uuid4

from scout.guard import (
    Confirmation,
    Guard,
    Outcome,
    Provenance,
    Tier,
    ToolCall,
    Verdict,
    accepts,
)
from scout.log import get_logger
from scout.plugins.manifest import MANIFEST_NAME, Manifest, ManifestError, read_manifest
from scout.router.rules import Rule
from scout.sdk import (
    AimedKeyboard,
    Capabilities,
    Context,
    PermissionDeniedError,
    Result,
    context_for,
)
from scout.sdk.context import ENDS_A_TASK

__all__ = ["LoadedPlugin", "Observer", "PluginHost", "PluginLoadError", "Starting"]

Observer = Callable[[Verdict, Mapping[str, Any], Result | None, str, UUID], Awaitable[None]]
"""What the audit log needs about one call: the verdict, the arguments it was
checked with, the result when it ran, what the user did to allow it, and the id
its row is to have."""

Starting = Callable[[Verdict, Mapping[str, Any], UUID], Awaitable[None]]
"""Told that a tool is about to run, so that the panel can show it running."""

log = get_logger(__name__)

TOOLS_MODULE = "tools.py"

GRANTED_FILES = frozenset({"fs.read:granted", "fs.write:granted"})
"""What a tool that works on the user's files holds (F19)."""


class PluginLoadError(Exception):
    """A plugin folder the core will not run."""


@dataclass(frozen=True, slots=True)
class LoadedPlugin:
    """A plugin whose manifest and code agree."""

    manifest: Manifest
    functions: dict[str, Callable[..., Any]]

    @property
    def id(self) -> str:
        return self.manifest.id

    @property
    def rules(self) -> list[Rule]:
        return self.manifest.rules


class _Aimed:
    """The keyboard a confirmed tool is handed: one window, and no other."""

    def __init__(self, keyboard: AimedKeyboard, window: int) -> None:
        self._keyboard = keyboard
        self._window = window

    async def type_text(self, text: str) -> None:
        await self._keyboard.type_into(self._window, text)


class _FromSource(importlib.abc.InspectLoader):
    """Imports one file from bytes already in hand.

    The ordinary loader prefers a cached `.pyc` to the source beside it, and
    can be told by that file not to compare the two. What the user approved is
    the source, so the source is the only thing compiled here, and nothing is
    written back for a later start to pick up.
    """

    def __init__(self, path: Path, source: bytes) -> None:
        self._path = path
        self._source = source

    def get_source(self, fullname: str) -> str:  # noqa: ARG002 - importlib's signature
        return importlib.util.decode_source(self._source)

    def get_code(self, fullname: str) -> CodeType:  # noqa: ARG002 - importlib's signature
        return self.source_to_code(self._source, str(self._path))


def _import_tools(path: Path, source: bytes, plugin_id: str) -> ModuleType:
    """Import a plugin's `tools.py` under a name of its own."""
    module_name = f"scout_plugin_{plugin_id}"
    specification = importlib.util.spec_from_file_location(
        module_name, path, loader=_FromSource(path, source)
    )
    if specification is None or specification.loader is None:  # pragma: no cover - import machinery
        raise PluginLoadError(f"{plugin_id} could not be imported")

    module = importlib.util.module_from_spec(specification)
    sys.modules[module_name] = module
    try:
        specification.loader.exec_module(module)
    except Exception as error:
        del sys.modules[module_name]
        raise PluginLoadError(f"{plugin_id} failed while loading: {error}") from error
    return module


def _checked_bytes(path: Path, checksums: Mapping[str, str] | None) -> bytes:
    """Read a file once, and refuse it if it is not the one that was checked."""
    if not path.is_file():
        raise PluginLoadError(f"{path.parent.name} has no {path.name}")
    raw = path.read_bytes()
    if checksums is not None and hashlib.sha256(raw).hexdigest() != checksums.get(path.name):
        raise PluginLoadError(f"{path.name} changed while {path.parent.name} was being loaded")
    return raw


class PluginHost:
    """Loads plugins, holds what they declared, and calls their tools.

    Args:
        guard: The Guard every call goes through.
        capabilities: What the core can do. Each plugin gets a context built
            from its own granted permissions and nothing else.
    """

    def __init__(self, guard: Guard, capabilities: Capabilities) -> None:
        #: Called after every decision, whichever route asked for it.
        #:
        #: The audit log has to hold every tool call (stage 12), and both
        #: routes reach a tool through this class -- the rule route calls
        #: `call` directly and the brain route reaches it through the agent
        #: loop. Recording in the pipeline would therefore have missed every
        #: call the model made, which is exactly what it did miss until this
        #: existed. One hook in the one place everything passes through.
        self.observer: Observer | None = None
        #: Called before a tool runs, with the id its row will have (F17 §4.4).
        self.starting: Starting | None = None
        self._guard = guard
        self._capabilities = capabilities
        self._plugins: dict[str, LoadedPlugin] = {}

    @property
    def capabilities(self) -> Capabilities:
        """What the plugins may reach, before their permissions narrow it down."""
        return self._capabilities

    @capabilities.setter
    def capabilities(self, capabilities: Capabilities) -> None:
        """Replace them. Start-up only, and for one reason.

        `modes` (T2.3) is a capability that runs other tools, so it needs the
        host -- and cannot exist before the host does. Rather than make the
        host build its own capabilities, start-up sets this once, after both
        exist. A plugin cannot reach it: `Context` exposes capabilities, never
        the host.
        """
        self._capabilities = capabilities

    @property
    def plugins(self) -> dict[str, LoadedPlugin]:
        return dict(self._plugins)

    @property
    def rules(self) -> list[Rule]:
        """Every phrase of every loaded plugin, for the router."""
        rules: list[Rule] = []
        for plugin in self._plugins.values():
            rules.extend(plugin.rules)
        return rules

    def load(
        self,
        folder: Path,
        *,
        approved: bool = True,
        granted: frozenset[str] | None = None,
        checksums: Mapping[str, str] | None = None,
    ) -> LoadedPlugin:
        """Load one plugin folder.

        Args:
            folder: The folder holding `plugin.toml` and `tools.py`.
            approved: Whether the user has approved this plugin's permissions
                (step 4 of the lifecycle in `02-architecture.md` §4). A plugin
                loaded without approval is loaded with **no** permissions
                granted, so its tools are refused rather than silently working.
            granted: What the user actually approved, when that is not the
                whole manifest -- a plugin whose manifest grew a permission
                since approval keeps the old grant, and the Guard refuses the
                tool that needs the new one (F10 AC7).
            checksums: The SHA-256 of each file the approval covers, by name.
                What is loaded is read once and compared with these, so a file
                swapped after the folder was checked does not run (F10 §4.4).

        Raises:
            PluginLoadError: The manifest is wrong, the code is missing, or the
                two disagree.
        """
        declared_in = _checked_bytes(folder / MANIFEST_NAME, checksums)
        try:
            manifest = read_manifest(folder, raw=declared_in)
        except ManifestError as error:
            raise PluginLoadError(str(error)) from error

        code = folder / TOOLS_MODULE
        module = _import_tools(code, _checked_bytes(code, checksums), manifest.id)
        functions: dict[str, Callable[..., Any]] = {}
        for declared in manifest.tools:
            function = getattr(module, declared.name, None)
            if function is None:
                raise PluginLoadError(
                    f"{manifest.id} declares {declared.name} but does not define it"
                )
            missing = set(declared.params) - set(_argument_names(function))
            if missing:
                # The manifest and the code disagree, which would otherwise
                # surface as a TypeError in the middle of someone's command.
                raise PluginLoadError(
                    f"{manifest.id}.{declared.name} declares {sorted(missing)}, "
                    "which the function does not take"
                )
            functions[declared.name] = function

        if approved:
            self._guard.grant(
                manifest.id,
                frozenset(manifest.permissions) if granted is None else granted,
            )
        loaded = LoadedPlugin(manifest=manifest, functions=functions)
        self._plugins[manifest.id] = loaded
        log.info(
            "plugins.loaded",
            plugin=manifest.id,
            version=manifest.version,
            tools=len(functions),
            phrases=len(loaded.rules),
            approved=approved,
        )
        return loaded

    def unload(self, plugin_id: str) -> bool:
        """Stop offering a plugin's tools, and take its grants away (T2.6).

        Not the reverse of `load`: the module stays imported, because Python
        has no way to unimport it that is worth the bugs. What goes is the
        host's record of its tools and the Guard's grant, so a call is refused
        rather than running against a plugin the user turned off.
        """
        if plugin_id not in self._plugins:
            return False
        del self._plugins[plugin_id]
        self._guard.grant(plugin_id, frozenset())
        log.info("plugins.unloaded", plugin=plugin_id)
        return True

    def load_all(self, root: Path) -> list[LoadedPlugin]:
        """Load every plugin folder under `root`, skipping what will not load.

        One broken plugin does not stop the others: a user whose assistant
        refuses to start because of a plugin they installed last week has no
        way to find that out.
        """
        loaded: list[LoadedPlugin] = []
        for folder in sorted(path for path in root.iterdir() if path.is_dir()):
            try:
                loaded.append(self.load(folder))
            except PluginLoadError as error:
                log.warning("plugins.skipped", plugin=folder.name, problem=error)
        return loaded

    def tool_call(self, plugin: str, tool: str, arguments: dict[str, Any]) -> ToolCall:
        """Build the call the Guard will check, from what the manifest says."""
        loaded = self._plugins.get(plugin)
        if loaded is None:
            raise PluginLoadError(f"{plugin} is not loaded")
        declared = loaded.manifest.tool(tool)
        if declared is None:
            raise PluginLoadError(f"{plugin} has no tool called {tool}")
        return ToolCall(
            plugin=plugin,
            tool=tool,
            arguments=arguments,
            tier=declared.tier,
            permissions=tuple(loaded.manifest.permissions),
            params=declared.params,
            refuse_when_untrusted=declared.refuse_when_untrusted,
            instead=declared.instead,
            outside_effect=declared.outside_effect,
        )

    async def call(
        self,
        plugin: str,
        tool: str,
        arguments: dict[str, Any],
        *,
        provenance: Provenance | None = None,
    ) -> tuple[Verdict, Result | None]:
        """Check a call with the Guard and run it if it is allowed.

        Returns:
            The verdict, and the result when the tool actually ran. A verdict
            that needs confirmation comes back with no result: the caller asks
            the user and then calls `call_confirmed`.
        """
        call = self.tool_call(plugin, tool, arguments)
        verdict = self._guard.check(call, provenance)
        if verdict.outcome is not Outcome.ALLOWED:
            # A refusal is reported; a call waiting for a confirmation is not,
            # because it has not happened yet and the pipeline records it when
            # it does -- or records the denial if the user says no.
            if verdict.outcome is Outcome.REFUSED:
                await self._observed(verdict, call.arguments, None, "denied")
                return verdict, None
            objection = await self._objection(call)
            if objection is not None:
                refused = replace(
                    verdict,
                    outcome=Outcome.REFUSED,
                    confirmation=Confirmation.REFUSED,
                    reason=objection,
                )
                await self._observed(refused, call.arguments, None, "denied")
                return refused, None
            verdict = await self._previewed(call, verdict)
            if verdict.outcome is Outcome.REFUSED:
                await self._observed(verdict, call.arguments, None, "denied")
                return verdict, None
            return await self._noting_the_window(call, verdict), None
        return verdict, await self._recorded(call, verdict, provenance, "none")

    async def call_confirmed(
        self,
        verdict: Verdict,
        arguments: dict[str, Any],
        *,
        provenance: Provenance | None = None,
        kind: str = "click",
    ) -> Result:
        """Run a call the user has just confirmed.

        The verdict is required, and it must be one that asked for
        confirmation: this cannot be used to run something the Guard refused,
        and it cannot be reached without having asked.
        """
        if not verdict.needs_confirmation:
            raise PluginLoadError("that verdict did not ask for a confirmation")
        allowed = accepts(verdict.confirmation)
        if kind not in allowed:
            # The answer does not answer the question that was asked. A T3
            # action confirmed by a spoken yes is the "someone else in the
            # room" threat (`04-security-privacy.md` §3), and the panel showing
            # the right two buttons is a drawing: the frame carries whatever it
            # likes, so the check belongs here, where every route passes.
            log.warning(
                "plugins.wrong_confirmation",
                plugin=verdict.plugin,
                tool=verdict.tool,
                tier=int(verdict.tier),
                kind=kind,
            )
            await self._observed(verdict, dict(arguments), None, "denied")
            return Result.failed(
                f"a {verdict.tier.label} action needs {' or '.join(allowed)}, not {kind}",
                code="wrong_confirmation",
            )
        call = self.tool_call(verdict.plugin, verdict.tool, arguments)
        # Checked again, because the arguments are passed again: a confirmation
        # flow that trusts the first check is a flow where the user confirms
        # one thing and another runs.
        rechecked = self._guard.check(call, provenance)
        if rechecked.outcome is Outcome.REFUSED:
            await self._observed(rechecked, call.arguments, None, "denied")
            return Result.failed(rechecked.reason, code="refused")
        return await self._recorded(call, verdict, provenance, kind, window=verdict.window)

    async def _recorded(
        self,
        call: ToolCall,
        verdict: Verdict,
        provenance: Provenance | None,
        confirmation: str,
        *,
        window: int | None = None,
    ) -> Result:
        """Run a call that may run, saying so before and after."""
        action_id = uuid4()
        if self.starting is not None:
            try:
                await self.starting(verdict, call.arguments, action_id)
            except Exception as error:  # noqa: BLE001 - announcing is not the request
                log.warning("plugins.starting_failed", error=type(error).__name__)
        try:
            result = await self._run(call, provenance, window=window)
        except asyncio.CancelledError:
            # Stopped by the user or by the time limit. It may have done its
            # work by then, so it leaves a row like any other call (ADR 0013).
            stopped = Result.failed(f"{call.tool} was stopped", code="stopped")
            await self._observed(verdict, call.arguments, stopped, confirmation, action_id)
            raise
        await self._observed(verdict, call.arguments, result, confirmation, action_id)
        return result

    async def _objection(self, call: ToolCall) -> str | None:
        """Why there is no point in asking about this call, if there is none.

        F19 §4.6: a name that is already taken is said instead of asked about.
        The core looks, not the plugin: none of a plugin's code runs before the
        user has said yes. It can only turn a question into a refusal.
        """
        files = self._capabilities.files
        if files is None or not GRANTED_FILES & set(call.permissions):
            return None
        try:
            return await files.objection(call.arguments, changes=call.tier >= Tier.SENSITIVE)
        except Exception as error:  # noqa: BLE001 - the tool makes the same check itself
            log.warning("plugins.objection_failed", error=type(error).__name__)
            return None

    async def _previewed(self, call: ToolCall, verdict: Verdict) -> Verdict:
        """Look at a browser step before asking about it (F20 §4.6).

        What would be refused is not asked about, and the question says where.
        """
        browser = self._capabilities.automation
        if browser is None or "browser.automate" not in call.permissions:
            return verdict
        preview = await browser.preview(call.tool, call.arguments)
        if preview.objection is not None:
            return replace(
                verdict,
                outcome=Outcome.REFUSED,
                confirmation=Confirmation.REFUSED,
                reason=preview.objection,
                ends_task=preview.code in ENDS_A_TASK,
            )
        return replace(verdict, site=preview.site, listed=preview.fields)

    async def _noting_the_window(self, call: ToolCall, verdict: Verdict) -> Verdict:
        """Remember what is in front as the question is asked.

        By the time it is answered something else may be, and "type this into
        the window in front" was agreed to about the one the user was looking
        at (F13 §4.3).
        """
        keyboard = self._capabilities.keyboard
        if "keyboard.type" not in call.permissions or not isinstance(keyboard, AimedKeyboard):
            return verdict
        return replace(verdict, window=await keyboard.front())

    async def _run(
        self, call: ToolCall, provenance: Provenance | None, *, window: int | None = None
    ) -> Result:
        loaded = self._plugins[call.plugin]
        function = loaded.functions[call.tool]
        ctx = self._context_for(loaded, provenance, window)
        try:
            result = await function(ctx, **call.arguments)
        except PermissionDeniedError as error:
            # The plugin reached for an API it was not granted. Said plainly,
            # with the scope named: it is the author's mistake to fix, and the
            # message holds nothing but the plugin id and a scope (F10 AC7).
            log.warning("plugins.tool_denied", plugin=call.plugin, tool=call.tool)
            return Result.failed(str(error), code="permission_denied")
        except Exception as error:  # noqa: BLE001 - a plugin's bug is not the core's crash
            log.warning(
                "plugins.tool_failed",
                plugin=call.plugin,
                tool=call.tool,
                error=type(error).__name__,
            )
            return Result.failed(
                f"{call.tool} did not work: {type(error).__name__}", code="tool_error"
            )
        if not isinstance(result, Result):
            return Result.failed(
                f"{call.tool} returned something that is not a result", code="bad_tool"
            )
        log.info(
            "plugins.tool_finished", plugin=call.plugin, tool=call.tool, **result.as_log_fields()
        )
        return result

    async def _observed(
        self,
        verdict: Verdict,
        arguments: Mapping[str, Any],
        result: Result | None,
        confirmation: str,
        action_id: UUID | None = None,
    ) -> None:
        """Tell the observer what happened, and never let it break the turn.

        A recorder that raises must not undo a tool call that already ran: the
        action happened whether or not the row was written, and the log says so
        rather than the user's command failing for a reason inside Scout.
        """
        if self.observer is None:
            return
        try:
            await self.observer(verdict, arguments, result, confirmation, action_id or uuid4())
        except Exception as error:  # noqa: BLE001 - recording is not the request
            log.warning("plugins.observer_failed", error=type(error).__name__)

    def _context_for(
        self, loaded: LoadedPlugin, provenance: Provenance | None, window: int | None
    ) -> Context:
        capabilities = self._capabilities
        if window is not None and isinstance(capabilities.keyboard, AimedKeyboard):
            capabilities = replace(capabilities, keyboard=_Aimed(capabilities.keyboard, window))
        return context_for(
            loaded.id,
            list(loaded.manifest.permissions),
            capabilities,
            untrusted=bool(provenance and provenance.untrusted),
        )


def _argument_names(function: Callable[..., Any]) -> tuple[str, ...]:
    import inspect  # noqa: PLC0415 - only needed here, and only at load time

    return tuple(list(inspect.signature(function).parameters)[1:])
