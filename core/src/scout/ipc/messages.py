"""Every core-to-UI message, as a typed model (T0.14).

One class per `type` in `05-ipc-protocol.md` §11, each carrying its direction so
the TypeScript generator can emit the two unions the shell needs. The models are
the protocol: anything not described here cannot be sent or received, because
`parse_frame` validates against the discriminated union and the core closes the
connection on an unknown type rather than guessing.

Field names are the wire names, snake_case, unchanged on both sides.
"""

from __future__ import annotations

import json
from typing import Annotated, Any, ClassVar, Final, Literal
from uuid import UUID

from pydantic import Field, TypeAdapter, ValidationError

from scout.ipc.protocol import (
    Confidence,
    ConfirmationKind,
    Direction,
    EmptyPayload,
    Frame,
    Language,
    OrbState,
    Payload,
    RiskTier,
    Route,
)

__all__ = [
    "MESSAGES",
    "Message",
    "MessageError",
    "ToCoreMessage",
    "ToShellMessage",
    "parse_frame",
]


class MessageError(Exception):
    """A frame could not be understood. The connection closes; nothing is guessed."""


# --- Handshake and lifecycle (§4) -------------------------------------------


class HelloPayload(Payload):
    token: str = Field(min_length=32, description="Hex token from SCOUT_IPC_TOKEN")
    client: Literal["desktop-shell"]
    client_version: str


class Hello(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["hello"] = "hello"
    payload: HelloPayload


class HelloOkPayload(Payload):
    core_version: str
    profile_name: str
    state: OrbState
    mode: str | None
    offline: bool
    muted: bool


class HelloOk(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["hello.ok"] = "hello.ok"
    payload: HelloOkPayload


class Ping(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["ping"] = "ping"
    payload: EmptyPayload = EmptyPayload()


class Pong(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["pong"] = "pong"
    payload: EmptyPayload = EmptyPayload()


class ShutdownPayload(Payload):
    reason: Literal["user", "update", "fatal"]


class Shutdown(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["shutdown"] = "shutdown"
    payload: ShutdownPayload


# --- State and capture (§5) --------------------------------------------------


class StateChangedPayload(Payload):
    state: OrbState
    session_id: UUID | None
    level: Annotated[float, Field(ge=0.0, le=1.0)] | None = None


class StateChanged(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["state.changed"] = "state.changed"
    payload: StateChangedPayload


class CaptureStartPayload(Payload):
    trigger: Literal["hotkey", "wake_word", "ui"]
    dictation: bool = False


class CaptureStart(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["capture.start"] = "capture.start"
    payload: CaptureStartPayload


class CaptureStopPayload(Payload):
    reason: Literal["hotkey_released", "ui"]


class CaptureStop(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["capture.stop"] = "capture.stop"
    payload: CaptureStopPayload


class CancelPayload(Payload):
    session_id: UUID | None
    source: Literal["escape", "voice", "ui"]


class Cancel(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["cancel"] = "cancel"
    payload: CancelPayload


class MicMutePayload(Payload):
    muted: bool


class MicMute(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["mic.mute"] = "mic.mute"
    payload: MicMutePayload


# --- Transcription and commands (§6) ----------------------------------------


class TranscriptPartialPayload(Payload):
    session_id: UUID
    text: str


class TranscriptPartial(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["transcript.partial"] = "transcript.partial"
    payload: TranscriptPartialPayload


class TranscriptFinalPayload(Payload):
    session_id: UUID
    command_id: UUID
    text: str
    language: Language
    confidence: Confidence
    stt_ms: Annotated[int, Field(ge=0)]


class TranscriptFinal(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["transcript.final"] = "transcript.final"
    payload: TranscriptFinalPayload


class CommandSubmitPayload(Payload):
    text: Annotated[str, Field(min_length=1, max_length=2000)]
    session_id: UUID | None


class CommandSubmit(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["command.submit"] = "command.submit"
    payload: CommandSubmitPayload


class CommandRoutedPayload(Payload):
    command_id: UUID
    route: Route
    intent: str | None
    confidence: Confidence | None


class CommandRouted(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["command.routed"] = "command.routed"
    payload: CommandRoutedPayload


class CommandFinishedPayload(Payload):
    command_id: UUID
    status: Literal["ok", "failed", "cancelled", "refused"]
    total_ms: Annotated[int, Field(ge=0)]
    steps: Annotated[int, Field(ge=0, le=8)]


class CommandFinished(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["command.finished"] = "command.finished"
    payload: CommandFinishedPayload


class ReplyTextPayload(Payload):
    command_id: UUID
    text: str
    spoken: bool


class ReplyText(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["reply.text"] = "reply.text"
    payload: ReplyTextPayload


class ClarificationRequestedPayload(Payload):
    command_id: UUID
    question: str


class ClarificationRequested(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["clarification.requested"] = "clarification.requested"
    payload: ClarificationRequestedPayload


class ClarificationAnsweredPayload(Payload):
    command_id: UUID
    answer: str


class ClarificationAnswered(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["clarification.answered"] = "clarification.answered"
    payload: ClarificationAnsweredPayload


class TtsStatePayload(Payload):
    playing: bool
    command_id: UUID | None


class TtsState(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["tts.state"] = "tts.state"
    payload: TtsStatePayload


# --- Guard and actions (§7) --------------------------------------------------


class ConfirmationRequestedPayload(Payload):
    confirmation_id: UUID
    command_id: UUID
    plugin_id: str
    tool: str
    summary: str = Field(description='One line the user reads: "Move 3 files to Archive"')
    risk_tier: Annotated[int, Field(ge=0, le=3)]
    accepts: list[ConfirmationKind] = Field(min_length=1)
    args_preview: dict[str, Any] = Field(description="Masked arguments, for the panel")
    untrusted: bool
    reason: str | None = Field(description="Why the Guard asked, under the question itself")


class ConfirmationRequested(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["confirmation.requested"] = "confirmation.requested"
    payload: ConfirmationRequestedPayload


class ConfirmationAnsweredPayload(Payload):
    confirmation_id: UUID
    granted: bool
    kind: ConfirmationKind
    typed_text: str | None


class ConfirmationAnswered(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["confirmation.answered"] = "confirmation.answered"
    payload: ConfirmationAnsweredPayload


class ActionStartedPayload(Payload):
    action_id: UUID
    command_id: UUID
    seq: Annotated[int, Field(ge=0)]
    plugin_id: str
    tool: str
    args: dict[str, Any] = Field(description="As the row stores them; sensitive values are ***")
    risk_tier: RiskTier


class ActionStarted(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["action.started"] = "action.started"
    payload: ActionStartedPayload


class ActionFinishedPayload(Payload):
    action_id: UUID
    status: Literal["ok", "failed", "refused", "undone"]
    confirmation: Literal["none", "voice", "click", "typed", "denied"]
    undoable: bool
    error: str | None = Field(description="The code the row keeps, never a stack trace")
    duration_ms: Annotated[int, Field(ge=0)]


class ActionFinished(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["action.finished"] = "action.finished"
    payload: ActionFinishedPayload


class ActionUndoPayload(Payload):
    action_id: UUID


class ActionUndo(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["action.undo"] = "action.undo"
    payload: ActionUndoPayload


class ActionsVerify(Frame):
    """Check the audit chain, because the user asked (F17 §4.9)."""

    direction: ClassVar[Direction] = "to_core"
    type: Literal["actions.verify"] = "actions.verify"
    payload: EmptyPayload = EmptyPayload()


class LogProblem(Payload):
    action_id: UUID | None = Field(description="Null when the problem is with the whole log")
    problem: str


class ActionsVerifiedPayload(Payload):
    checked: Annotated[int, Field(ge=0)]
    ok: bool
    problems: Annotated[tuple[LogProblem, ...], Field(max_length=50)]


class ActionsVerified(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["actions.verified"] = "actions.verified"
    payload: ActionsVerifiedPayload


# --- Plugins, modes, settings (§8) -------------------------------------------


class PluginTool(Payload):
    name: str
    description: str
    risk_tier: RiskTier


class PluginPermissionRequestedPayload(Payload):
    request_id: UUID
    plugin_id: str
    name: str
    version: str
    source: Literal["builtin", "local", "registry"]
    permissions: list[str]
    permission_words: list[str] = Field(
        default_factory=list,
        description="`permissions`, one sentence each, as the screen shows them (T2.3)",
    )
    tools: list[PluginTool]


class PluginPermissionRequested(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["plugin.permission.requested"] = "plugin.permission.requested"
    payload: PluginPermissionRequestedPayload


class PluginPermissionAnsweredPayload(Payload):
    request_id: UUID
    granted: bool
    permissions: list[str] = Field(description="The subset the user approved")


class PluginPermissionAnswered(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["plugin.permission.answered"] = "plugin.permission.answered"
    payload: PluginPermissionAnsweredPayload


class PluginStateChangedPayload(Payload):
    plugin_id: str
    enabled: bool
    reason: Literal["user", "kill_switch", "load_failed", "version_mismatch"] | None


class PluginStateChanged(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["plugin.state.changed"] = "plugin.state.changed"
    payload: PluginStateChangedPayload


class PluginRow(Payload):
    """One installed plugin, as the settings screen lists it (F10 §5)."""

    plugin_id: str
    name: str
    version: str
    source: Literal["builtin", "local", "registry"]
    state: Literal["loaded", "pending", "disabled", "error"]
    permissions: list[str]
    permission_words: list[str] = Field(
        description="The same scopes in plain words; the shell shows these (T2.3)"
    )
    tools: int
    declared: list[PluginTool] = Field(
        default_factory=list,
        description="What each tool is and the tier it runs at, for the approval screen",
    )
    problem: str | None = Field(default=None, description="Why it is not loaded, for the user")


class PluginsListedPayload(Payload):
    plugins: list[PluginRow]


class PluginsListed(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["plugins.listed"] = "plugins.listed"
    payload: PluginsListedPayload


class PluginsRescan(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["plugins.rescan"] = "plugins.rescan"
    payload: EmptyPayload = EmptyPayload()


class PluginsSetEnabledPayload(Payload):
    plugin_id: str
    enabled: bool


class PluginsSetEnabled(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["plugins.set_enabled"] = "plugins.set_enabled"
    payload: PluginsSetEnabledPayload


class PluginsRemovePayload(Payload):
    plugin_id: str


class PluginsRemove(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["plugins.remove"] = "plugins.remove"
    payload: PluginsRemovePayload


class ModeActivatePayload(Payload):
    mode: str | None


class ModeActivate(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["mode.activate"] = "mode.activate"
    payload: ModeActivatePayload


class ModeChangedPayload(Payload):
    mode: str | None
    allowed_tools: list[str] | None = Field(description="Null means the default set")


class ModeChanged(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["mode.changed"] = "mode.changed"
    payload: ModeChangedPayload


class SettingsSetPayload(Payload):
    key: str
    value: Any = Field(description="Validated against that key's schema in the core")


class SettingsSet(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["settings.set"] = "settings.set"
    payload: SettingsSetPayload


class RemoteConfigPayload(Payload):
    config: str = Field(
        max_length=16_000, description="The signed file's text. The shell checked the signature"
    )


class RemoteConfigChanged(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["remote.config"] = "remote.config"
    payload: RemoteConfigPayload


class SettingsChangedPayload(Payload):
    key: str
    value: Any = Field(description="Masked for sensitive keys")


class SettingValue(Payload):
    """One setting as it is now."""

    key: str
    value: Any = Field(description="Null where null is a choice, as in keeping things for good")
    applies: Literal["now", "next_start"] = Field(description="When a change to it is in force")


class ProviderSetting(Payload):
    """A kind of model, and whether it has a key. Never any part of the key."""

    kind: str
    model: str | None
    address: str | None
    has_key: bool
    needs_key: bool
    supported: bool = Field(description="Whether this version can use it")


class SettingsListedPayload(Payload):
    """What the settings screen shows (F18 settings screen §4.2)."""

    settings: tuple[SettingValue, ...]
    providers: tuple[ProviderSetting, ...]


class SettingsListed(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["settings.listed"] = "settings.listed"
    payload: SettingsListedPayload


class ProviderChangedPayload(Payload):
    """Which model answers, and whether what the user says stays here (F22 §4.7)."""

    name: str | None = Field(description="None when no model is set up")
    local: bool = Field(description="The model runs on this laptop")
    speech_local: bool = Field(description="Speech is transcribed on this laptop")
    offline: bool = Field(description="The switch is on, so both of them are")
    note: str | None = Field(default=None, description="A warning the user should read")


class ProviderChanged(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["provider.changed"] = "provider.changed"
    payload: ProviderChangedPayload


class SettingsChanged(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["settings.changed"] = "settings.changed"
    payload: SettingsChangedPayload


# --- Panel data (§9) ---------------------------------------------------------

QueryResource = Literal[
    "actions",
    "commands",
    "memories",
    "tasks",
    "plugins",
    "metrics",
    "providers",
]
MutateResource = Literal["memories", "tasks", "plugins", "providers"]


class QueryPayload(Payload):
    resource: QueryResource
    filter: dict[str, Any] = Field(default_factory=dict)
    limit: Annotated[int, Field(ge=1, le=200)] = 50
    cursor: str | None = None


class Query(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["query"] = "query"
    payload: QueryPayload


class QueryResultPayload(Payload):
    resource: QueryResource
    rows: list[dict[str, Any]] = Field(description="Shape per resource; sensitive fields masked")
    next_cursor: str | None


class QueryResult(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["query.result"] = "query.result"
    payload: QueryResultPayload


class MutatePayload(Payload):
    resource: MutateResource
    op: Literal["create", "update", "delete"]
    id: str | None
    data: dict[str, Any] = Field(default_factory=dict)


class Mutate(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["mutate"] = "mutate"
    payload: MutatePayload


class MutateResultPayload(Payload):
    ok: bool
    id: str | None
    error: str | None


class MutateResult(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["mutate.result"] = "mutate.result"
    payload: MutateResultPayload


class DataExportPayload(Payload):
    scope: Literal["all"]


class DataExport(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["data.export"] = "data.export"
    payload: DataExportPayload


class DataExportReadyPayload(Payload):
    path: str
    bytes: Annotated[int, Field(ge=0)]


class DataExportReady(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["data.export.ready"] = "data.export.ready"
    payload: DataExportReadyPayload


class DataErasePayload(Payload):
    scope: Literal["all", "last_hour", "memories"]
    confirm_text: Literal["DELETE"] = Field(
        description="Typed by the user; the one string that authorises erasure"
    )
    keys: bool = Field(
        default=False,
        description="With `all`: the provider keys in Credential Manager too. The user is asked",
    )


class DataErase(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["data.erase"] = "data.erase"
    payload: DataErasePayload


class DataErasedPayload(Payload):
    scope: Literal["all", "last_hour", "memories"]
    left: list[str] = Field(
        default_factory=list, description="Files and entries that could not be removed, by name"
    )


class DataErased(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["data.erased"] = "data.erased"
    payload: DataErasedPayload


# --- Notifications and errors (§10) ------------------------------------------


class ReminderFiredPayload(Payload):
    task_id: UUID
    title: str
    remind_at: str
    late: bool = False
    """Whether its time passed while Scout was not running (F14 §4.5).

    The shell says so in the notification. "Submit the form" at nine in the
    morning, with nothing to say it was due last night, is a reminder the user
    reads as now."""


class ReminderFired(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["reminder.fired"] = "reminder.fired"
    payload: ReminderFiredPayload


class DraftReadyPayload(Payload):
    """The whole of what Scout is about to deliver or type (F13 §5, T2.38).

    `args_preview` on the confirmation beside this one carries `***` for the
    same argument, because ADR 0009 masks what the manifest marks sensitive and
    `write_draft`'s text is marked. Masking the panel too would leave the user
    agreeing to deliver something they cannot read, and F13 §6 says the
    opposite: "The confirmation shows the whole draft, not a summary of it."

    So the draft travels here instead, with three things true of it: it belongs
    to one confirmation and the panel drops it when that question is answered;
    it is never written to the audit log or the database (F13 §7); and it is
    never logged, at any level.
    """

    confirmation_id: UUID
    """Which question this is the text for."""

    text: str
    """The draft, whole. Not truncated: the point is that the user reads it."""

    destination: Literal["clipboard", "window"]
    """Where it goes if they say yes. `window` means it will be typed."""


class DraftReady(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["draft.ready"] = "draft.ready"
    payload: DraftReadyPayload


class BriefingLine(Payload):
    """One line of the start-up briefing, and what it is about (F16 §5)."""

    kind: Literal["greeting", "tasks", "reminders", "nothing"]
    text: str


class BriefingReadyPayload(Payload):
    lines: tuple[BriefingLine, ...]
    spoken: bool


class BriefingReady(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["briefing.ready"] = "briefing.ready"
    payload: BriefingReadyPayload


class BriefingDismissed(Frame):
    """The user cut the briefing off: a key, a click or a command (AC5)."""

    direction: ClassVar[Direction] = "to_core"
    type: Literal["briefing.dismissed"] = "briefing.dismissed"
    payload: Payload = Payload()


TaskStatus = Literal["open", "done", "cancelled"]
"""The three states `06-data-model.md` gives a task. The same three the
`tasks.status` column checks, so the panel and the table cannot drift."""


class TaskRow(Payload):
    """One task, as the panel shows it (F14 §5).

    Four fields and no notes: the panel is a list to glance at, and the notes
    are the long part the user wrote for themselves.
    """

    task_id: UUID
    title: str
    remind_at: str | None
    status: TaskStatus


class TasksListedPayload(Payload):
    tasks: list[TaskRow] = Field(default_factory=list)


class TasksListed(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["tasks.listed"] = "tasks.listed"
    payload: TasksListedPayload


class TasksUpdatedPayload(Payload):
    """Completing or cancelling from the panel.

    `status` is where it is going, not what it did: the panel has a Done button
    and a Cancel button, and `06-data-model.md` already names the two states
    they lead to. An open task cannot be "updated" to open.
    """

    task_id: UUID
    status: Literal["done", "cancelled"]


class TasksUpdated(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["tasks.updated"] = "tasks.updated"
    payload: TasksUpdatedPayload


MemoryKind = Literal["fact", "preference", "note", "episode"]
"""What a remembered line is, as `06-data-model.md` declares it."""

MEMORY_WINDOW_MINUTES: Final = 60
"""The window "forget the last hour" means (F15 §4.5)."""


class MemoryRow(Payload):
    """One memory, as the panel shows it (F15 §7)."""

    memory_id: UUID
    content: str
    kind: MemoryKind
    importance: int = Field(ge=1, le=5)
    pinned: bool
    created_at: str


class MemoriesListedPayload(Payload):
    memories: list[MemoryRow] = Field(default_factory=list)


class MemoriesListed(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["memories.listed"] = "memories.listed"
    payload: MemoriesListedPayload


class MemoryProposedPayload(Payload):
    """The line Scout would save, for the user to approve (F15 §4.2).

    Nothing is written until the answer comes back: a proposal is a question,
    and the question is the whole point of the feature. The content is here in
    full because the user is being asked to agree to these exact words.
    """

    proposal_id: UUID
    content: str
    kind: MemoryKind
    source: str | None = None
    """What Scout had read when it came to propose this, or None where nothing
    was. Shown beside the line, because who wrote it is what the user is
    deciding on (F15 AC6)."""


class MemoryProposed(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["memory.proposed"] = "memory.proposed"
    payload: MemoryProposedPayload


class MemoryApprovedPayload(Payload):
    """The answer to one proposal. `approved: false` drops it, saving nothing."""

    proposal_id: UUID
    approved: bool


class MemoryApproved(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["memory.approved"] = "memory.approved"
    payload: MemoryApprovedPayload


class MemoriesUpdatedPayload(Payload):
    """Edit, pin or forget, from the panel (F15 §5).

    `forget` goes through the `memory` plugin's own tool, so a click is in the
    audit chain beside a spoken "forget that" (T2.43); edit and pin have no
    tool at all, which is deliberate -- there is nothing the brain may do to a
    memory except read it.
    """

    memory_id: UUID
    op: Literal["edit", "pin", "unpin", "forget"]
    content: str | None = Field(default=None, max_length=500)


class MemoriesUpdated(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["memories.updated"] = "memories.updated"
    payload: MemoriesUpdatedPayload


class MemoriesForgetRecentPayload(Payload):
    """ "Forget the last hour" as a button (F15 §4.5).

    The window travels with the frame rather than being assumed, because the
    panel says what it is about to do and the two have to agree.
    """

    minutes: int = Field(default=MEMORY_WINDOW_MINUTES, ge=1, le=1440)


class MemoriesForgetRecent(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["memories.forget_recent"] = "memories.forget_recent"
    payload: MemoriesForgetRecentPayload


class SuggestionOfferedPayload(Payload):
    suggestion_id: UUID
    command_id: UUID
    text: str


class SuggestionOffered(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["suggestion.offered"] = "suggestion.offered"
    payload: SuggestionOfferedPayload


class SuggestionAnsweredPayload(Payload):
    suggestion_id: UUID
    accepted: bool


class SuggestionAnswered(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["suggestion.answered"] = "suggestion.answered"
    payload: SuggestionAnsweredPayload


class MetricsUpdatedPayload(Payload):
    day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    commands: Annotated[int, Field(ge=0)]
    ok: Annotated[int, Field(ge=0)]
    avg_total_ms: Annotated[int, Field(ge=0)] | None
    tokens: Annotated[int, Field(ge=0)]


class MetricsUpdated(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["metrics.updated"] = "metrics.updated"
    payload: MetricsUpdatedPayload


# --- First-run setup (§12 of 07-quality.md, T2.41) ---------------------------

SetupStep = Literal["name", "provider", "models", "privacy", "demo"]


class SetupStatusPayload(Payload):
    """What first-run setup still needs. Sent when the shell connects.

    Not "has the user seen the wizard": the core reports what is actually
    missing, so a key that was removed or a models folder that was cleared puts
    the step back rather than leaving the user at an app that cannot answer.

    No secret is in here, and none could be: `has_key` is whether Credential
    Manager holds one, which is a fact about the keyring and not a key.
    """

    remaining: tuple[SetupStep, ...]
    display_name: str
    provider: str | None
    has_key: bool
    offline: bool
    models_missing: tuple[str, ...]
    models_total: Annotated[int, Field(ge=0)]
    completed_version: str | None


class SetupStatus(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["setup.status"] = "setup.status"
    payload: SetupStatusPayload


class MicTestPayload(Payload):
    on: bool


class MicTest(Frame):
    """Start or stop the microphone test in setup (T3.31)."""

    direction: ClassVar[Direction] = "to_core"
    type: Literal["mic.test"] = "mic.test"
    payload: MicTestPayload


class MicLevelPayload(Payload):
    level: Annotated[float, Field(ge=0.0, le=1.0)]
    running: bool
    problem: str | None


class MicLevel(Frame):
    """How loud the microphone test hears. The last one has `running` false."""

    direction: ClassVar[Direction] = "to_shell"
    type: Literal["mic.level"] = "mic.level"
    payload: MicLevelPayload


class ModeDetail(Payload):
    """One mode, as the editor shows it."""

    id: str
    name: str
    phrases: list[str]
    steps: list[dict[str, Any]]
    allow_only: bool


class ModeTool(Payload):
    """Something a step may do: T0 or T1, with what it needs filled in."""

    plugin: str
    tool: str
    description: str
    params: dict[str, Any]


class ModesListedPayload(Payload):
    modes: list[ModeDetail]
    tools: list[ModeTool]


class ModesListed(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["modes.listed"] = "modes.listed"
    payload: ModesListedPayload


class ModesSavedPayload(Payload):
    id: str | None
    name: str
    phrases: list[str]
    steps: list[dict[str, Any]]
    allow_only: bool


class ModesSaved(Frame):
    """Create or change a mode. A refusal is an `error` naming the step."""

    direction: ClassVar[Direction] = "to_core"
    type: Literal["modes.saved"] = "modes.saved"
    payload: ModesSavedPayload


class ModesDeletedPayload(Payload):
    id: str


class ModesDeleted(Frame):
    direction: ClassVar[Direction] = "to_core"
    type: Literal["modes.deleted"] = "modes.deleted"
    payload: ModesDeletedPayload


class SetupRefresh(Frame):
    """Ask for `setup.status` again.

    The shell needs this because one step happens outside IPC: a provider key
    goes straight to Credential Manager (§8), so the core cannot know it was
    stored until somebody asks it to look.
    """

    direction: ClassVar[Direction] = "to_core"
    type: Literal["setup.refresh"] = "setup.refresh"
    payload: EmptyPayload = EmptyPayload()


class SetupCompleted(Frame):
    """The user finished the wizard: the privacy screen was read, the demo ran."""

    direction: ClassVar[Direction] = "to_core"
    type: Literal["setup.completed"] = "setup.completed"
    payload: EmptyPayload = EmptyPayload()


class ModelsEnsure(Frame):
    """Download whatever `models.toml` pins and this machine does not have."""

    direction: ClassVar[Direction] = "to_core"
    type: Literal["models.ensure"] = "models.ensure"
    payload: EmptyPayload = EmptyPayload()


class ModelsProgressPayload(Payload):
    """One model's download, as it goes.

    `total_bytes` is the size `models.toml` pins, not the length the server
    announced: a server reporting a different size is serving a different file.
    """

    name: str
    done_bytes: Annotated[int, Field(ge=0)]
    total_bytes: Annotated[int, Field(ge=0)]
    index: Annotated[int, Field(ge=1)]
    of: Annotated[int, Field(ge=1)]


class ModelsProgress(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["models.progress"] = "models.progress"
    payload: ModelsProgressPayload


class ModelsReadyPayload(Payload):
    """The end of a download run, whether or not it worked."""

    installed: tuple[str, ...]
    still_missing: tuple[str, ...]
    error: str | None = Field(
        default=None,
        description="One sentence naming the model and what went wrong, or null",
    )


class ModelsReady(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["models.ready"] = "models.ready"
    payload: ModelsReadyPayload


ErrorCode = Literal[
    "provider_unavailable",
    "budget_exceeded",
    "mic_unavailable",
    "plugin_timeout",
    "admin_window_blocked",
    "model_missing",
    "db_locked",
    "not_undoable",
    "bad_query",
    "setting_refused",
    "internal",
]


class ErrorPayload(Payload):
    code: ErrorCode
    message: str = Field(
        description="One user-facing sentence. No stack traces, no paths outside "
        "the Scout folders, no secrets."
    )
    command_id: UUID | None
    retryable: bool


class Error(Frame):
    direction: ClassVar[Direction] = "to_shell"
    type: Literal["error"] = "error"
    payload: ErrorPayload


# --- The unions --------------------------------------------------------------

ToCoreMessage = Annotated[
    Hello
    | Ping
    | CaptureStart
    | CaptureStop
    | Cancel
    | MicMute
    | CommandSubmit
    | ClarificationAnswered
    | ConfirmationAnswered
    | ActionUndo
    | ActionsVerify
    | PluginPermissionAnswered
    | PluginsRescan
    | PluginsSetEnabled
    | PluginsRemove
    | ModeActivate
    | SettingsSet
    | RemoteConfigChanged
    | SetupRefresh
    | MicTest
    | MicLevel
    | ModesListed
    | ModesSaved
    | ModesDeleted
    | SetupCompleted
    | ModelsEnsure
    | Query
    | Mutate
    | DataExport
    | DataErase
    | SuggestionAnswered
    | BriefingDismissed
    | TasksUpdated
    | MemoryApproved
    | MemoriesUpdated
    | MemoriesForgetRecent,
    Field(discriminator="type"),
]

ToShellMessage = Annotated[
    HelloOk
    | Pong
    | Shutdown
    | StateChanged
    | TranscriptPartial
    | TranscriptFinal
    | CommandRouted
    | CommandFinished
    | ReplyText
    | ClarificationRequested
    | TtsState
    | ConfirmationRequested
    | ActionStarted
    | ActionFinished
    | ActionsVerified
    | PluginPermissionRequested
    | PluginStateChanged
    | PluginsListed
    | ModeChanged
    | SettingsListed
    | SettingsChanged
    | ProviderChanged
    | SetupStatus
    | ModelsProgress
    | ModelsReady
    | QueryResult
    | MutateResult
    | DataExportReady
    | DataErased
    | ReminderFired
    | TasksListed
    | MemoriesListed
    | MemoryProposed
    | SuggestionOffered
    | MetricsUpdated
    | BriefingReady
    | DraftReady
    | Error,
    Field(discriminator="type"),
]

Message = Annotated[ToCoreMessage | ToShellMessage, Field(discriminator="type")]

#: Every message class, in the order the spec's index lists them. The generator
#: and the tests both walk this rather than importing names one at a time, so a
#: new message cannot be added to the protocol and forgotten by either.
MESSAGES: tuple[type[Frame], ...] = (
    Hello,
    HelloOk,
    Ping,
    Pong,
    Shutdown,
    StateChanged,
    CaptureStart,
    CaptureStop,
    Cancel,
    MicMute,
    TranscriptPartial,
    TranscriptFinal,
    CommandSubmit,
    CommandRouted,
    CommandFinished,
    ReplyText,
    ClarificationRequested,
    ClarificationAnswered,
    TtsState,
    ConfirmationRequested,
    ConfirmationAnswered,
    ActionStarted,
    ActionFinished,
    ActionUndo,
    ActionsVerify,
    ActionsVerified,
    PluginPermissionRequested,
    PluginPermissionAnswered,
    PluginStateChanged,
    PluginsListed,
    PluginsRescan,
    PluginsSetEnabled,
    PluginsRemove,
    ModeActivate,
    ModeChanged,
    SettingsSet,
    RemoteConfigChanged,
    SettingsListed,
    SettingsChanged,
    ProviderChanged,
    SetupStatus,
    SetupRefresh,
    MicTest,
    MicLevel,
    ModesListed,
    ModesSaved,
    ModesDeleted,
    SetupCompleted,
    ModelsEnsure,
    ModelsProgress,
    ModelsReady,
    Query,
    QueryResult,
    Mutate,
    MutateResult,
    DataExport,
    DataExportReady,
    DataErase,
    DataErased,
    ReminderFired,
    BriefingReady,
    BriefingDismissed,
    DraftReady,
    TasksListed,
    TasksUpdated,
    MemoriesForgetRecent,
    MemoriesListed,
    MemoriesUpdated,
    MemoryApproved,
    MemoryProposed,
    SuggestionOffered,
    SuggestionAnswered,
    MetricsUpdated,
    Error,
)

_TO_CORE_ADAPTER: TypeAdapter[ToCoreMessage] = TypeAdapter(ToCoreMessage)
_TO_SHELL_ADAPTER: TypeAdapter[ToShellMessage] = TypeAdapter(ToShellMessage)
MAX_FRAME_BYTES = 1024 * 1024


def parse_frame(raw: str | bytes, *, expect: Direction = "to_core") -> Frame:
    """Validate one frame.

    Args:
        raw: The UTF-8 JSON frame as received.
        expect: Which direction this side accepts. The core accepts
            ``to_core`` only, so a shell message replayed at the core is
            rejected by type rather than merely by content.

    Raises:
        MessageError: The frame is too large, is not JSON, is not an object, or
            does not match any message of that direction.
    """
    if len(raw) > MAX_FRAME_BYTES:
        raise MessageError(f"frame is larger than {MAX_FRAME_BYTES} bytes")

    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MessageError("frame is not valid UTF-8 JSON") from exc

    if not isinstance(data, dict):
        raise MessageError("frame is not a JSON object")

    adapter = _TO_CORE_ADAPTER if expect == "to_core" else _TO_SHELL_ADAPTER
    try:
        return adapter.validate_python(data)
    except ValidationError as exc:
        # The message is not echoed back: a rejected frame may hold a bad token
        # or an injected payload, and neither belongs in a reply or a log line.
        raise MessageError(
            f"frame does not match any {expect} message ({exc.error_count()} problems)"
        ) from exc
