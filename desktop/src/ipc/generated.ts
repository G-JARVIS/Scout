// Generated from the core's Pydantic models. Do not edit.
//
// Source: core/src/scout/ipc/messages.py
// Regenerate: python scripts/generate_ipc_types.py
// CI runs `--check` and fails if this file is out of date.
//
// Field names are the wire names: snake_case on both sides, unchanged.

export const PROTOCOL_VERSION = "1.0";

export const CLOSE_CODES = {
  BAD_TOKEN: 4401,
  HANDSHAKE_TIMEOUT: 4408,
  ALREADY_CONNECTED: 4409,
  FRAME_TOO_LARGE: 4413,
  PROTOCOL_MISMATCH: 4426,
  SHUTTING_DOWN: 1001,
} as const;

export interface EnvelopeBase {
  protocol: string;
  /** UUID */
  id: string;
  /** ISO 8601 UTC, millisecond precision */
  ts: string;
  /** The id this message answers, for request/response pairs */
  corr_id: string | null;
}

export type Direction = "to_core" | "to_shell";

export type OrbState = "idle" | "listening" | "transcribing" | "thinking" | "confirming" | "acting" | "speaking";

export type Language = "en-IN" | "hi-IN" | "hinglish";

export type Route = "rule" | "llm" | "dictation" | "panel";

export type ConfirmationKind = "voice" | "click" | "typed";

export type QueryResource = "actions" | "commands" | "memories" | "tasks" | "plugins" | "metrics" | "providers";

export type MutateResource = "memories" | "tasks" | "plugins" | "providers";

export type TaskStatus = "open" | "done" | "cancelled";

export type MemoryKind = "fact" | "preference" | "note" | "episode";

export type SetupStep = "name" | "provider" | "models" | "privacy" | "demo";

export type ErrorCode = "provider_unavailable" | "budget_exceeded" | "mic_unavailable" | "plugin_timeout" | "admin_window_blocked" | "model_missing" | "db_locked" | "not_undoable" | "bad_query" | "setting_refused" | "internal";

export interface HelloPayload {
  /** Hex token from SCOUT_IPC_TOKEN */
  token: string;
  client: "desktop-shell";
  client_version: string;
}

export interface HelloOkPayload {
  core_version: string;
  profile_name: string;
  state: OrbState;
  mode: string | null;
  offline: boolean;
  muted: boolean;
}

export type EmptyPayload = Record<string, never>;

export interface ShutdownPayload {
  reason: "user" | "update" | "fatal";
}

export interface StateChangedPayload {
  state: OrbState;
  session_id: string | null;
  level: number | null;
}

export interface CaptureStartPayload {
  trigger: "hotkey" | "wake_word" | "ui";
  dictation: boolean;
}

export interface CaptureStopPayload {
  reason: "hotkey_released" | "ui";
}

export interface CancelPayload {
  session_id: string | null;
  source: "escape" | "voice" | "ui";
}

export interface MicMutePayload {
  muted: boolean;
}

export interface TranscriptPartialPayload {
  session_id: string;
  text: string;
}

export interface TranscriptFinalPayload {
  session_id: string;
  command_id: string;
  text: string;
  language: Language;
  confidence: number;
  stt_ms: number;
}

export interface CommandSubmitPayload {
  text: string;
  session_id: string | null;
}

export interface CommandRoutedPayload {
  command_id: string;
  route: Route;
  intent: string | null;
  confidence: number | null;
}

export interface CommandFinishedPayload {
  command_id: string;
  status: "ok" | "failed" | "cancelled" | "refused";
  total_ms: number;
  steps: number;
}

export interface ReplyTextPayload {
  command_id: string;
  text: string;
  spoken: boolean;
}

export interface ClarificationRequestedPayload {
  command_id: string;
  question: string;
}

export interface ClarificationAnsweredPayload {
  command_id: string;
  answer: string;
}

export interface TtsStatePayload {
  playing: boolean;
  command_id: string | null;
}

export interface ConfirmationRequestedPayload {
  confirmation_id: string;
  command_id: string;
  plugin_id: string;
  tool: string;
  /** One line the user reads: "Move 3 files to Archive" */
  summary: string;
  risk_tier: number;
  accepts: ConfirmationKind[];
  /** Masked arguments, for the panel */
  args_preview: Record<string, unknown>;
  untrusted: boolean;
  /** Why the Guard asked, under the question itself */
  reason: string | null;
}

export interface ConfirmationAnsweredPayload {
  confirmation_id: string;
  granted: boolean;
  kind: ConfirmationKind;
  typed_text: string | null;
}

export interface ActionStartedPayload {
  action_id: string;
  command_id: string;
  seq: number;
  plugin_id: string;
  tool: string;
  /** As the row stores them; sensitive values are *** */
  args: Record<string, unknown>;
  risk_tier: number;
}

export interface ActionFinishedPayload {
  action_id: string;
  status: "ok" | "failed" | "refused" | "undone";
  confirmation: "none" | "voice" | "click" | "typed" | "denied";
  undoable: boolean;
  /** The code the row keeps, never a stack trace */
  error: string | null;
  duration_ms: number;
}

export interface ActionUndoPayload {
  action_id: string;
}

export interface ActionsVerifiedPayload {
  checked: number;
  ok: boolean;
  problems: LogProblem[];
}

export interface LogProblem {
  /** Null when the problem is with the whole log */
  action_id: string | null;
  problem: string;
}

export interface PluginPermissionRequestedPayload {
  request_id: string;
  plugin_id: string;
  name: string;
  version: string;
  source: "builtin" | "local" | "registry";
  permissions: string[];
  /** `permissions`, one sentence each, as the screen shows them (T2.3) */
  permission_words: string[];
  tools: PluginTool[];
}

export interface PluginTool {
  name: string;
  description: string;
  risk_tier: number;
}

export interface PluginPermissionAnsweredPayload {
  request_id: string;
  granted: boolean;
  /** The subset the user approved */
  permissions: string[];
}

export interface PluginStateChangedPayload {
  plugin_id: string;
  enabled: boolean;
  reason: "user" | "kill_switch" | "load_failed" | "version_mismatch" | null;
}

export interface PluginsListedPayload {
  plugins: PluginRow[];
}

export interface PluginRow {
  plugin_id: string;
  name: string;
  version: string;
  source: "builtin" | "local" | "registry";
  state: "loaded" | "pending" | "disabled" | "error";
  permissions: string[];
  /** The same scopes in plain words; the shell shows these (T2.3) */
  permission_words: string[];
  tools: number;
  /** What each tool is and the tier it runs at, for the approval screen */
  declared: PluginTool[];
  /** Why it is not loaded, for the user */
  problem: string | null;
}

export interface PluginsSetEnabledPayload {
  plugin_id: string;
  enabled: boolean;
}

export interface PluginsRemovePayload {
  plugin_id: string;
}

export interface ModeActivatePayload {
  mode: string | null;
}

export interface ModeChangedPayload {
  mode: string | null;
  /** Null means the default set */
  allowed_tools: string[] | null;
}

export interface SettingsSetPayload {
  key: string;
  /** Validated against that key's schema in the core */
  value: unknown;
}

export interface RemoteConfigPayload {
  /** The signed file's text. The shell checked the signature */
  config: string;
}

export interface SettingsListedPayload {
  settings: SettingValue[];
  providers: ProviderSetting[];
}

export interface SettingValue {
  key: string;
  /** Null where null is a choice, as in keeping things for good */
  value: unknown;
  /** When a change to it is in force */
  applies: "now" | "next_start";
}

export interface ProviderSetting {
  kind: string;
  model: string | null;
  address: string | null;
  has_key: boolean;
  needs_key: boolean;
  /** Whether this version can use it */
  supported: boolean;
}

export interface SettingsChangedPayload {
  key: string;
  /** Masked for sensitive keys */
  value: unknown;
}

export interface ProviderChangedPayload {
  /** None when no model is set up */
  name: string | null;
  /** The model runs on this laptop */
  local: boolean;
  /** Speech is transcribed on this laptop */
  speech_local: boolean;
  /** The switch is on, so both of them are */
  offline: boolean;
  /** A warning the user should read */
  note: string | null;
}

export interface SetupStatusPayload {
  remaining: SetupStep[];
  display_name: string;
  provider: string | null;
  has_key: boolean;
  offline: boolean;
  models_missing: string[];
  models_total: number;
  completed_version: string | null;
}

export interface MicTestPayload {
  on: boolean;
}

export interface MicLevelPayload {
  level: number;
  running: boolean;
  problem: string | null;
}

export interface ModesListedPayload {
  modes: ModeDetail[];
  tools: ModeTool[];
}

export interface ModeDetail {
  id: string;
  name: string;
  phrases: string[];
  steps: (Record<string, unknown>)[];
  allow_only: boolean;
}

export interface ModeTool {
  plugin: string;
  tool: string;
  description: string;
  params: Record<string, unknown>;
}

export interface ModesSavedPayload {
  id: string | null;
  name: string;
  phrases: string[];
  steps: (Record<string, unknown>)[];
  allow_only: boolean;
}

export interface ModesDeletedPayload {
  id: string;
}

export interface ModelsProgressPayload {
  name: string;
  done_bytes: number;
  total_bytes: number;
  index: number;
  of: number;
}

export interface ModelsReadyPayload {
  installed: string[];
  still_missing: string[];
  /** One sentence naming the model and what went wrong, or null */
  error: string | null;
}

export interface QueryPayload {
  resource: QueryResource;
  filter: Record<string, unknown>;
  limit: number;
  cursor: string | null;
}

export interface QueryResultPayload {
  resource: QueryResource;
  /** Shape per resource; sensitive fields masked */
  rows: (Record<string, unknown>)[];
  next_cursor: string | null;
}

export interface MutatePayload {
  resource: MutateResource;
  op: "create" | "update" | "delete";
  id: string | null;
  data: Record<string, unknown>;
}

export interface MutateResultPayload {
  ok: boolean;
  id: string | null;
  error: string | null;
}

export interface DataExportPayload {
  scope: "all";
}

export interface DataExportReadyPayload {
  path: string;
  bytes: number;
}

export interface DataErasePayload {
  scope: "all" | "last_hour" | "memories";
  /** Typed by the user; the one string that authorises erasure */
  confirm_text: "DELETE";
  /** With `all`: the provider keys in Credential Manager too. The user is asked */
  keys: boolean;
}

export interface DataErasedPayload {
  scope: "all" | "last_hour" | "memories";
  /** Files and entries that could not be removed, by name */
  left: string[];
}

export interface ReminderFiredPayload {
  task_id: string;
  title: string;
  remind_at: string;
  late: boolean;
}

export interface BriefingReadyPayload {
  lines: BriefingLine[];
  spoken: boolean;
}

export interface BriefingLine {
  kind: "greeting" | "tasks" | "reminders" | "nothing";
  text: string;
}

export type Payload = Record<string, never>;

export interface DraftReadyPayload {
  confirmation_id: string;
  text: string;
  destination: "clipboard" | "window";
}

export interface TasksListedPayload {
  tasks: TaskRow[];
}

export interface TaskRow {
  task_id: string;
  title: string;
  remind_at: string | null;
  status: TaskStatus;
}

export interface TasksUpdatedPayload {
  task_id: string;
  status: "done" | "cancelled";
}

export interface MemoriesForgetRecentPayload {
  minutes: number;
}

export interface MemoriesListedPayload {
  memories: MemoryRow[];
}

export interface MemoryRow {
  memory_id: string;
  content: string;
  kind: MemoryKind;
  importance: number;
  pinned: boolean;
  created_at: string;
}

export interface MemoriesUpdatedPayload {
  memory_id: string;
  op: "edit" | "pin" | "unpin" | "forget";
  content: string | null;
}

export interface MemoryApprovedPayload {
  proposal_id: string;
  approved: boolean;
}

export interface MemoryProposedPayload {
  proposal_id: string;
  content: string;
  kind: MemoryKind;
  source: string | null;
}

export interface SuggestionOfferedPayload {
  suggestion_id: string;
  command_id: string;
  text: string;
}

export interface SuggestionAnsweredPayload {
  suggestion_id: string;
  accepted: boolean;
}

export interface MetricsUpdatedPayload {
  day: string;
  commands: number;
  ok: number;
  avg_total_ms: number | null;
  tokens: number;
}

export interface ErrorPayload {
  code: ErrorCode;
  /** One user-facing sentence. No stack traces, no paths outside the Scout folders, no secrets. */
  message: string;
  command_id: string | null;
  retryable: boolean;
}

export interface HelloMessage extends EnvelopeBase {
  type: "hello";
  payload: HelloPayload;
}

export interface HelloOkMessage extends EnvelopeBase {
  type: "hello.ok";
  payload: HelloOkPayload;
}

export interface PingMessage extends EnvelopeBase {
  type: "ping";
  payload: EmptyPayload;
}

export interface PongMessage extends EnvelopeBase {
  type: "pong";
  payload: EmptyPayload;
}

export interface ShutdownMessage extends EnvelopeBase {
  type: "shutdown";
  payload: ShutdownPayload;
}

export interface StateChangedMessage extends EnvelopeBase {
  type: "state.changed";
  payload: StateChangedPayload;
}

export interface CaptureStartMessage extends EnvelopeBase {
  type: "capture.start";
  payload: CaptureStartPayload;
}

export interface CaptureStopMessage extends EnvelopeBase {
  type: "capture.stop";
  payload: CaptureStopPayload;
}

export interface CancelMessage extends EnvelopeBase {
  type: "cancel";
  payload: CancelPayload;
}

export interface MicMuteMessage extends EnvelopeBase {
  type: "mic.mute";
  payload: MicMutePayload;
}

export interface TranscriptPartialMessage extends EnvelopeBase {
  type: "transcript.partial";
  payload: TranscriptPartialPayload;
}

export interface TranscriptFinalMessage extends EnvelopeBase {
  type: "transcript.final";
  payload: TranscriptFinalPayload;
}

export interface CommandSubmitMessage extends EnvelopeBase {
  type: "command.submit";
  payload: CommandSubmitPayload;
}

export interface CommandRoutedMessage extends EnvelopeBase {
  type: "command.routed";
  payload: CommandRoutedPayload;
}

export interface CommandFinishedMessage extends EnvelopeBase {
  type: "command.finished";
  payload: CommandFinishedPayload;
}

export interface ReplyTextMessage extends EnvelopeBase {
  type: "reply.text";
  payload: ReplyTextPayload;
}

export interface ClarificationRequestedMessage extends EnvelopeBase {
  type: "clarification.requested";
  payload: ClarificationRequestedPayload;
}

export interface ClarificationAnsweredMessage extends EnvelopeBase {
  type: "clarification.answered";
  payload: ClarificationAnsweredPayload;
}

export interface TtsStateMessage extends EnvelopeBase {
  type: "tts.state";
  payload: TtsStatePayload;
}

export interface ConfirmationRequestedMessage extends EnvelopeBase {
  type: "confirmation.requested";
  payload: ConfirmationRequestedPayload;
}

export interface ConfirmationAnsweredMessage extends EnvelopeBase {
  type: "confirmation.answered";
  payload: ConfirmationAnsweredPayload;
}

export interface ActionStartedMessage extends EnvelopeBase {
  type: "action.started";
  payload: ActionStartedPayload;
}

export interface ActionFinishedMessage extends EnvelopeBase {
  type: "action.finished";
  payload: ActionFinishedPayload;
}

export interface ActionUndoMessage extends EnvelopeBase {
  type: "action.undo";
  payload: ActionUndoPayload;
}

export interface ActionsVerifyMessage extends EnvelopeBase {
  type: "actions.verify";
  payload: EmptyPayload;
}

export interface ActionsVerifiedMessage extends EnvelopeBase {
  type: "actions.verified";
  payload: ActionsVerifiedPayload;
}

export interface PluginPermissionRequestedMessage extends EnvelopeBase {
  type: "plugin.permission.requested";
  payload: PluginPermissionRequestedPayload;
}

export interface PluginPermissionAnsweredMessage extends EnvelopeBase {
  type: "plugin.permission.answered";
  payload: PluginPermissionAnsweredPayload;
}

export interface PluginStateChangedMessage extends EnvelopeBase {
  type: "plugin.state.changed";
  payload: PluginStateChangedPayload;
}

export interface PluginsListedMessage extends EnvelopeBase {
  type: "plugins.listed";
  payload: PluginsListedPayload;
}

export interface PluginsRescanMessage extends EnvelopeBase {
  type: "plugins.rescan";
  payload: EmptyPayload;
}

export interface PluginsSetEnabledMessage extends EnvelopeBase {
  type: "plugins.set_enabled";
  payload: PluginsSetEnabledPayload;
}

export interface PluginsRemoveMessage extends EnvelopeBase {
  type: "plugins.remove";
  payload: PluginsRemovePayload;
}

export interface ModeActivateMessage extends EnvelopeBase {
  type: "mode.activate";
  payload: ModeActivatePayload;
}

export interface ModeChangedMessage extends EnvelopeBase {
  type: "mode.changed";
  payload: ModeChangedPayload;
}

export interface SettingsSetMessage extends EnvelopeBase {
  type: "settings.set";
  payload: SettingsSetPayload;
}

export interface RemoteConfigChangedMessage extends EnvelopeBase {
  type: "remote.config";
  payload: RemoteConfigPayload;
}

export interface SettingsListedMessage extends EnvelopeBase {
  type: "settings.listed";
  payload: SettingsListedPayload;
}

export interface SettingsChangedMessage extends EnvelopeBase {
  type: "settings.changed";
  payload: SettingsChangedPayload;
}

export interface ProviderChangedMessage extends EnvelopeBase {
  type: "provider.changed";
  payload: ProviderChangedPayload;
}

export interface SetupStatusMessage extends EnvelopeBase {
  type: "setup.status";
  payload: SetupStatusPayload;
}

export interface SetupRefreshMessage extends EnvelopeBase {
  type: "setup.refresh";
  payload: EmptyPayload;
}

export interface MicTestMessage extends EnvelopeBase {
  type: "mic.test";
  payload: MicTestPayload;
}

export interface MicLevelMessage extends EnvelopeBase {
  type: "mic.level";
  payload: MicLevelPayload;
}

export interface ModesListedMessage extends EnvelopeBase {
  type: "modes.listed";
  payload: ModesListedPayload;
}

export interface ModesSavedMessage extends EnvelopeBase {
  type: "modes.saved";
  payload: ModesSavedPayload;
}

export interface ModesDeletedMessage extends EnvelopeBase {
  type: "modes.deleted";
  payload: ModesDeletedPayload;
}

export interface SetupCompletedMessage extends EnvelopeBase {
  type: "setup.completed";
  payload: EmptyPayload;
}

export interface ModelsEnsureMessage extends EnvelopeBase {
  type: "models.ensure";
  payload: EmptyPayload;
}

export interface ModelsProgressMessage extends EnvelopeBase {
  type: "models.progress";
  payload: ModelsProgressPayload;
}

export interface ModelsReadyMessage extends EnvelopeBase {
  type: "models.ready";
  payload: ModelsReadyPayload;
}

export interface QueryMessage extends EnvelopeBase {
  type: "query";
  payload: QueryPayload;
}

export interface QueryResultMessage extends EnvelopeBase {
  type: "query.result";
  payload: QueryResultPayload;
}

export interface MutateMessage extends EnvelopeBase {
  type: "mutate";
  payload: MutatePayload;
}

export interface MutateResultMessage extends EnvelopeBase {
  type: "mutate.result";
  payload: MutateResultPayload;
}

export interface DataExportMessage extends EnvelopeBase {
  type: "data.export";
  payload: DataExportPayload;
}

export interface DataExportReadyMessage extends EnvelopeBase {
  type: "data.export.ready";
  payload: DataExportReadyPayload;
}

export interface DataEraseMessage extends EnvelopeBase {
  type: "data.erase";
  payload: DataErasePayload;
}

export interface DataErasedMessage extends EnvelopeBase {
  type: "data.erased";
  payload: DataErasedPayload;
}

export interface ReminderFiredMessage extends EnvelopeBase {
  type: "reminder.fired";
  payload: ReminderFiredPayload;
}

export interface BriefingReadyMessage extends EnvelopeBase {
  type: "briefing.ready";
  payload: BriefingReadyPayload;
}

export interface BriefingDismissedMessage extends EnvelopeBase {
  type: "briefing.dismissed";
  payload: Payload;
}

export interface DraftReadyMessage extends EnvelopeBase {
  type: "draft.ready";
  payload: DraftReadyPayload;
}

export interface TasksListedMessage extends EnvelopeBase {
  type: "tasks.listed";
  payload: TasksListedPayload;
}

export interface TasksUpdatedMessage extends EnvelopeBase {
  type: "tasks.updated";
  payload: TasksUpdatedPayload;
}

export interface MemoriesForgetRecentMessage extends EnvelopeBase {
  type: "memories.forget_recent";
  payload: MemoriesForgetRecentPayload;
}

export interface MemoriesListedMessage extends EnvelopeBase {
  type: "memories.listed";
  payload: MemoriesListedPayload;
}

export interface MemoriesUpdatedMessage extends EnvelopeBase {
  type: "memories.updated";
  payload: MemoriesUpdatedPayload;
}

export interface MemoryApprovedMessage extends EnvelopeBase {
  type: "memory.approved";
  payload: MemoryApprovedPayload;
}

export interface MemoryProposedMessage extends EnvelopeBase {
  type: "memory.proposed";
  payload: MemoryProposedPayload;
}

export interface SuggestionOfferedMessage extends EnvelopeBase {
  type: "suggestion.offered";
  payload: SuggestionOfferedPayload;
}

export interface SuggestionAnsweredMessage extends EnvelopeBase {
  type: "suggestion.answered";
  payload: SuggestionAnsweredPayload;
}

export interface MetricsUpdatedMessage extends EnvelopeBase {
  type: "metrics.updated";
  payload: MetricsUpdatedPayload;
}

export interface ErrorMessage extends EnvelopeBase {
  type: "error";
  payload: ErrorPayload;
}

export type ToCoreMessage =
  | HelloMessage
  | PingMessage
  | CaptureStartMessage
  | CaptureStopMessage
  | CancelMessage
  | MicMuteMessage
  | CommandSubmitMessage
  | ClarificationAnsweredMessage
  | ConfirmationAnsweredMessage
  | ActionUndoMessage
  | ActionsVerifyMessage
  | PluginPermissionAnsweredMessage
  | PluginsRescanMessage
  | PluginsSetEnabledMessage
  | PluginsRemoveMessage
  | ModeActivateMessage
  | SettingsSetMessage
  | RemoteConfigChangedMessage
  | SetupRefreshMessage
  | MicTestMessage
  | ModesSavedMessage
  | ModesDeletedMessage
  | SetupCompletedMessage
  | ModelsEnsureMessage
  | QueryMessage
  | MutateMessage
  | DataExportMessage
  | DataEraseMessage
  | BriefingDismissedMessage
  | TasksUpdatedMessage
  | MemoriesForgetRecentMessage
  | MemoriesUpdatedMessage
  | MemoryApprovedMessage
  | SuggestionAnsweredMessage;

export type ToShellMessage =
  | HelloOkMessage
  | PongMessage
  | ShutdownMessage
  | StateChangedMessage
  | TranscriptPartialMessage
  | TranscriptFinalMessage
  | CommandRoutedMessage
  | CommandFinishedMessage
  | ReplyTextMessage
  | ClarificationRequestedMessage
  | TtsStateMessage
  | ConfirmationRequestedMessage
  | ActionStartedMessage
  | ActionFinishedMessage
  | ActionsVerifiedMessage
  | PluginPermissionRequestedMessage
  | PluginStateChangedMessage
  | PluginsListedMessage
  | ModeChangedMessage
  | SettingsListedMessage
  | SettingsChangedMessage
  | ProviderChangedMessage
  | SetupStatusMessage
  | MicLevelMessage
  | ModesListedMessage
  | ModelsProgressMessage
  | ModelsReadyMessage
  | QueryResultMessage
  | MutateResultMessage
  | DataExportReadyMessage
  | DataErasedMessage
  | ReminderFiredMessage
  | BriefingReadyMessage
  | DraftReadyMessage
  | TasksListedMessage
  | MemoriesListedMessage
  | MemoryProposedMessage
  | SuggestionOfferedMessage
  | MetricsUpdatedMessage
  | ErrorMessage;

export type Message = ToCoreMessage | ToShellMessage;

export type MessageType = Message["type"];
