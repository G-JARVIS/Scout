// What the shell knows, and how a frame changes it (T1.26, T1.27).
//
// A reducer rather than state spread through components, for one reason: it can
// be tested against real frames with no DOM. The rules it carries -- which
// confirmation is open, whether the orb may show idle -- are the ones F9 calls
// Guard guarantees, and a rule inside a component is a rule nobody can see.

import {
  NO_FILTER,
  finishAction,
  landPage,
  startAction,
  type LogFilter,
  type LogRow,
  type PageKind,
} from "../actions/log";
import {
  add,
  finished,
  forgetDictated,
  started,
  stopped,
  type Entry,
} from "../conversation/entries";
import type { UnknownFrame } from "../ipc";
import type {
  ActionFinishedPayload,
  ActionStartedPayload,
  ActionsVerifiedPayload,
  BriefingLine,
  BriefingReadyPayload,
  ConfirmationKind,
  DataErasedPayload,
  ConfirmationRequestedPayload,
  DraftReadyPayload,
  MemoriesListedPayload,
  MemoryProposedPayload,
  MemoryRow,
  MicLevelPayload,
  ModesListedPayload,
  ModelsProgressPayload,
  ModelsReadyPayload,
  PluginPermissionRequestedPayload,
  PluginRow,
  PluginsListedPayload,
  ProviderChangedPayload,
  QueryResultPayload,
  SettingsListedPayload,
  SetupStatusPayload,
  StateChangedPayload,
  SuggestionOfferedPayload,
  TaskRow,
  TasksListedPayload,
  TranscriptFinalPayload,
} from "../ipc/generated";
import type { OrbView } from "../orb/state";
import { readUsage, type Usage } from "../usage/usage";

/** What the window can show. One at a time, in the order the top bar has them. */
export const SCREENS = ["talk", "log", "tasks", "memory", "usage", "settings"] as const;
export type Screen = (typeof SCREENS)[number];

/** The parts of the settings screen (F18 §4.5). */
export const SECTIONS = [
  "general",
  "voice",
  "wake",
  "model",
  "privacy",
  "modes",
  "plugins",
] as const;
export type Section = (typeof SECTIONS)[number];

/** What became of an export or a delete. */
export interface DataState {
  waiting: "export" | "erase" | null;
  /** Where the last export is. */
  path: string;
  problem: string;
  erased: DataErasedPayload | null;
}
const NO_DATA: DataState = { waiting: null, path: "", problem: "", erased: null };

export interface SessionState {
  view: OrbView;
  /** Why there is no core and will not be one, or empty. */
  failed: string;
  open: Screen;
  /** What was said and done in this window (F9 §4). */
  conversation: Entry[];
  /** The confirmation the user is being asked about, if any. */
  confirmation: ConfirmationRequestedPayload | null;
  /**
   * The whole draft behind the open confirmation, if it has one (T2.38).
   *
   * `args_preview` carries `***` for the same text, because ADR 0009 masks
   * what the manifest marks sensitive. F13 §6 wants the draft shown whole, so
   * it arrives here instead -- and is dropped the moment the question is
   * answered, because a draft kept after that is a copy nobody asked for.
   */
  draft: DraftReadyPayload | null;
  /** True when the microphone is muted (F4, T1.11). */
  muted: boolean;
  /** The last partial transcript, for the caption under the orb. */
  partial: string;
  /** Goes up when Ctrl+Space asks for the command box, which then takes the focus (F3). */
  boxAsked: number;
  /** The session a typed command continues, or null to start a new one. */
  sessionId: string | null;
  /**
   * The start-up briefing, until the user dismisses it (F16, T2.21).
   *
   * Empty means there is nothing to show -- either it has been dismissed or the
   * setting is off. The shell never decides what is in it: the core composes
   * the lines, because they come from the user's own tasks.
   */
  briefing: BriefingLine[];
  /** Every plugin the core found, as it last listed them (F10 §5). */
  plugins: PluginRow[];
  /**
   * The approval request the core is waiting on, by plugin id (F10 §4.3).
   *
   * The answer has to carry the `request_id` the core sent, so that an answer
   * to a screen the user saw ten minutes ago cannot approve a manifest that
   * has changed since.
   */
  pluginRequests: Record<string, string>;
  /**
   * What first-run setup still needs, as the core last said (T2.41).
   *
   * Null until the core answers, which is why the wizard does not open on a
   * disconnected shell: "nothing is set up" and "nobody has told us yet" look
   * the same from here, and only one of them is a reason to take over the
   * window.
   */
  setup: SetupStatusPayload | null;
  /** What the microphone test in setup hears. */
  mic: MicLevelPayload | null;
  /** The modes, for their editor. */
  modes: ModesListedPayload | null;
  /** Every setting as it is now, for the settings screen (F18). Null until told. */
  settings: SettingsListedPayload | null;
  section: Section;
  /** The changes not answered yet: the frame that asked, and what it would change. */
  settingAsked: Record<string, string>;
  /** Why the last change of a setting was refused, in the core's words, by its key. */
  settingRefused: Record<string, string>;
  data: DataState;
  /** The model download, while one is running (step 5 of §12). */
  download: ModelsProgressPayload | null;
  /** How the last download run ended, or null if none has. */
  models: ModelsReadyPayload | null;
  /** The open tasks, as the core last listed them (F14 §5, T2.16). */
  tasks: TaskRow[];
  /** Everything Scout remembers, as the core last listed it (F15 §7, T2.20). */
  memories: MemoryRow[];
  /**
   * The line Scout has offered to remember, if any (F15 §4.2).
   *
   * One at a time: a proposal is a question, and a pile of questions about
   * what to remember is a reason to stop using the feature. A new proposal
   * replaces the one on screen, which the user then has not answered -- and
   * an unanswered proposal saves nothing, which is the rule anyway.
   */
  proposal: MemoryProposedPayload | null;
  /** The rows of the log that have been fetched, newest first, and any running. */
  logRows: LogRow[];
  /** Where the next page starts, or null when there is none. */
  logCursor: string | null;
  logFilter: LogFilter;
  /**
   * The pages asked for and not answered yet, oldest first.
   *
   * The core answers in the order it was asked, so this is what says whether an
   * answer replaces the list, adds to it, or belongs to a filter the user has
   * since changed.
   */
  logAsked: PageKind[];
  /** Why the last thing asked of the log was not done, in the core's words. */
  logNote: string;
  /** What the last check of the log found, or that one is running. */
  logCheck: ActionsVerifiedPayload | "checking" | null;
  /** The numbers the core last sent, or null before it has. */
  usage: Usage | null;
  /** Goes up when a command is counted, so that an open panel asks again. */
  usageCounted: number;
  /** Where the user's words go, or null until the core has said (F22, T3.15). */
  provider: ProviderChangedPayload | null;
  /** The next step on offer, until it is answered or the user moves on (F21, T3.13). */
  suggestion: SuggestionOfferedPayload | null;
  /** Whether Scout offers any, or null until the core has said. */
  suggestionsOn: boolean | null;
  /** Why the last change of provider was refused, in the core's words. */
  providerProblem: string;
}

export const INITIAL: SessionState = {
  view: "disconnected",
  failed: "",
  open: "talk",
  conversation: [],
  confirmation: null,
  draft: null,
  muted: false,
  partial: "",
  boxAsked: 0,
  plugins: [],
  pluginRequests: {},
  tasks: [],
  memories: [],
  proposal: null,
  sessionId: null,
  briefing: [],
  setup: null,
  mic: null,
  modes: null,
  settings: null,
  section: "general",
  settingAsked: {},
  settingRefused: {},
  data: NO_DATA,
  download: null,
  models: null,
  logRows: [],
  logCursor: null,
  logFilter: NO_FILTER,
  logAsked: [],
  logNote: "",
  logCheck: null,
  usage: null,
  usageCounted: 0,
  provider: null,
  providerProblem: "",
  suggestion: null,
  suggestionsOn: null,
};

export type Action =
  | { kind: "connected" }
  | { kind: "disconnected"; failed?: string }
  | { kind: "frame"; frame: UnknownFrame }
  | { kind: "answered" }
  | { kind: "go"; to: Screen; section?: Section }
  | { kind: "box.open" }
  | { kind: "box.submitted"; id: string; text: string }
  | { kind: "briefing.dismissed" }
  | { kind: "plugins.answered"; pluginId: string }
  | { kind: "memory.answered" }
  | { kind: "log.filter"; filter: LogFilter }
  | { kind: "log.asked"; page: "first" | "more" }
  | { kind: "log.checking" }
  | { kind: "log.undoing" }
  | { kind: "setting.asked"; key: string; id: string | undefined }
  | { kind: "data.asked"; what: "export" | "erase" }
  | { kind: "suggestion.over" };

/**
 * The next state after something happens.
 *
 * An unknown frame leaves the state alone rather than resetting it: the
 * protocol grows, and a shell one version behind should keep showing an orb
 * rather than blanking at the first message it does not recognise.
 */
export function reduce(state: SessionState, action: Action): SessionState {
  switch (action.kind) {
    case "connected":
      return { ...state, view: "idle", failed: "" };

    case "disconnected":
      // F9 §4.6: a dead core must not look like a resting one. The pending
      // confirmation goes with it -- answering a core that is gone is not
      // possible, and leaving the panel up invites exactly that.
      return {
        ...state,
        view: "disconnected",
        failed: action.failed ?? "",
        conversation: stopped(state.conversation),
        confirmation: null,
        draft: null,
        partial: "",
        // A core that is gone sends nothing anywhere, and the next may differ.
        provider: null,
        suggestion: null,
        // Nothing is running any more, and nothing asked will be answered. The
        // rows stay: they happened.
        logRows: state.logRows.filter((row) => row.status !== "running"),
        logAsked: [],
        logCheck: state.logCheck === "checking" ? null : state.logCheck,
        settingAsked: {},
        data: { ...state.data, waiting: null },
      };

    case "answered":
      return { ...state, confirmation: null, draft: null };

    case "go":
      return {
        ...state,
        open: action.to,
        // An old answer to "does the log add up?" says nothing about now.
        ...(action.to === "log" ? { logNote: "", logCheck: null } : {}),
        ...(action.to === "settings"
          ? {
              section: action.section ?? state.section,
              settingRefused: {},
              providerProblem: "",
              data: { ...NO_DATA, waiting: state.data.waiting },
            }
          : {}),
      };

    case "box.open":
      return { ...state, open: "talk", boxAsked: state.boxAsked + 1 };

    case "box.submitted":
      // AC5: speaking or typing a command dismisses the briefing. A banner
      // that stays up while the user is working is an obstacle.
      return {
        ...state,
        open: "talk",
        briefing: [],
        conversation: add(state.conversation, {
          kind: "you",
          id: action.id,
          text: action.text,
          commandId: null,
        }),
      };

    case "briefing.dismissed":
      return { ...state, briefing: [] };

    case "plugins.answered": {
      // The request is spent either way: approved or declined, the core is no
      // longer waiting on it, and a second click must not answer it twice.
      const rest = Object.fromEntries(
        Object.entries(state.pluginRequests).filter(([pluginId]) => pluginId !== action.pluginId),
      );
      return { ...state, pluginRequests: rest };
    }

    case "memory.answered":
      // The card goes as soon as it is answered, either way: the core decides
      // what happens, and a card that lingers invites a second answer.
      return { ...state, proposal: null };

    case "log.filter":
      return { ...state, logFilter: action.filter };

    case "log.asked":
      return {
        ...state,
        logNote: "",
        logAsked:
          action.page === "more"
            ? [...state.logAsked, "more"]
            : [...state.logAsked.map((): PageKind => "stale"), "first"],
      };

    case "log.checking":
      return { ...state, logCheck: "checking" };

    case "log.undoing":
      return { ...state, logNote: "" };

    case "suggestion.over":
      return { ...state, suggestion: null };

    case "setting.asked": {
      const refused = Object.fromEntries(
        Object.entries(state.settingRefused).filter(([key]) => key !== action.key),
      );
      return {
        ...state,
        providerProblem: "",
        settingRefused: refused,
        settingAsked:
          action.id === undefined
            ? state.settingAsked
            : { ...state.settingAsked, [action.id]: action.key },
      };
    }

    case "data.asked":
      return { ...state, data: { ...NO_DATA, waiting: action.what } };

    case "frame":
      return fromFrame(state, action.frame);
  }
}

function fromFrame(state: SessionState, frame: UnknownFrame): SessionState {
  switch (frame.type) {
    case "state.changed": {
      const payload = frame.payload as unknown as StateChangedPayload;
      // The levels are for the orb (`orb.ts`): twenty a second would draw this
      // whole window twenty times a second for nothing.
      if (payload.state === state.view && payload.session_id === state.sessionId) return state;
      return {
        ...state,
        view: payload.state,
        // The core names the session; the shell repeats it back so a typed
        // follow-up continues the same conversation (F3 §4.2).
        sessionId: payload.session_id,
        // A state change away from confirming means the core stopped waiting.
        confirmation: payload.state === "confirming" ? state.confirmation : null,
        draft: payload.state === "confirming" ? state.draft : null,
      };
    }

    case "confirmation.requested": {
      const payload = frame.payload as unknown as ConfirmationRequestedPayload;
      // The draft, if any, arrives in its own frame right after this one. A
      // draft left over from the previous question is cleared here rather than
      // on arrival, so a confirmation that has none shows none.
      return { ...state, confirmation: payload, draft: null, view: "confirming" };
    }

    case "draft.ready": {
      const payload = frame.payload as unknown as DraftReadyPayload;
      // Only for the question that is actually open: a frame that names
      // another confirmation is late, and showing it would put one draft under
      // another draft's question.
      if (state.confirmation?.confirmation_id !== payload.confirmation_id) {
        return state;
      }
      return { ...state, draft: payload };
    }

    case "transcript.partial": {
      const text = frame.payload["text"];
      return { ...state, partial: typeof text === "string" ? text : state.partial };
    }

    case "transcript.final": {
      const { text, command_id } = frame.payload as unknown as TranscriptFinalPayload;
      return {
        ...state,
        partial: "",
        conversation: add(state.conversation, {
          kind: "you",
          id: frame.id,
          text,
          commandId: command_id,
        }),
      };
    }

    case "reply.text":
      return { ...state, conversation: said(state, frame, "scout", frame.payload["text"]) };

    case "clarification.requested":
      // F3 §5: answered in the box, so the question and the box have to be seen.
      return {
        ...state,
        open: "talk",
        boxAsked: state.boxAsked + 1,
        conversation: said(state, frame, "scout", frame.payload["question"]),
      };

    case "settings.changed": {
      // Sent on every connection as well as when it changes.
      if (frame.payload["key"] === "mic.muted") {
        const value = frame.payload["value"];
        return { ...state, muted: typeof value === "boolean" ? value : state.muted };
      }
      if (frame.payload["key"] === "suggestions") {
        const on = frame.payload["value"] === true;
        return { ...state, suggestionsOn: on, suggestion: on ? state.suggestion : null };
      }
      return state;
    }

    case "settings.listed": {
      return { ...state, settings: frame.payload as unknown as SettingsListedPayload };
    }

    case "data.export.ready":
      return { ...state, data: { ...NO_DATA, path: String(frame.payload["path"]) } };

    case "data.erased": {
      const erased = frame.payload as unknown as DataErasedPayload;
      const data = { ...NO_DATA, erased };
      // The core stops after this one, and the next is a first start.
      if (erased.scope === "all") return { ...INITIAL, muted: state.muted, data };
      return {
        ...state,
        data,
        conversation: erased.scope === "last_hour" ? [] : state.conversation,
      };
    }

    case "briefing.ready": {
      const payload = frame.payload as unknown as BriefingReadyPayload;
      return { ...state, briefing: [...payload.lines] };
    }

    case "setup.status": {
      const payload = frame.payload as unknown as SetupStatusPayload;
      return { ...state, setup: payload };
    }

    case "modes.listed": {
      return { ...state, modes: frame.payload as unknown as ModesListedPayload };
    }

    case "mic.level": {
      return { ...state, mic: frame.payload as unknown as MicLevelPayload };
    }

    case "models.progress": {
      const payload = frame.payload as unknown as ModelsProgressPayload;
      return { ...state, download: payload };
    }

    case "models.ready": {
      const payload = frame.payload as unknown as ModelsReadyPayload;
      // The bar goes away with the run that filled it: a finished download
      // that left a bar at 100% reads as still going.
      return { ...state, download: null, models: payload };
    }

    case "plugins.listed": {
      const payload = frame.payload as unknown as PluginsListedPayload;
      return { ...state, plugins: payload.plugins };
    }

    case "plugin.permission.requested": {
      // §4.3: a plugin nobody has approved is not loaded, so the screen that
      // asks is the only thing that can change that. It opens itself.
      const payload = frame.payload as unknown as PluginPermissionRequestedPayload;
      return {
        ...state,
        open: "settings",
        section: "plugins",
        pluginRequests: { ...state.pluginRequests, [payload.plugin_id]: payload.request_id },
      };
    }
    case "tasks.listed": {
      const payload = frame.payload as unknown as TasksListedPayload;
      return { ...state, tasks: payload.tasks };
    }

    case "memories.listed": {
      const payload = frame.payload as unknown as MemoriesListedPayload;
      return { ...state, memories: payload.memories };
    }

    case "memory.proposed": {
      // The card appears on its own: the question is Scout's, and a question
      // nobody is shown is a memory that is never saved (F15 §4.2).
      return { ...state, proposal: frame.payload as unknown as MemoryProposedPayload };
    }

    case "action.started": {
      const payload = frame.payload as unknown as ActionStartedPayload;
      return {
        ...state,
        logRows: startAction(state.logRows, state.logFilter, payload, frame.ts),
        conversation: started(state.conversation, payload, frame.ts),
      };
    }

    case "action.finished": {
      const payload = frame.payload as unknown as ActionFinishedPayload;
      return {
        ...state,
        logRows: finishAction(state.logRows, payload),
        conversation: finished(state.conversation, payload),
      };
    }

    case "query.result": {
      const payload = frame.payload as unknown as QueryResultPayload;
      if (payload.resource === "metrics") return { ...state, usage: readUsage(payload.rows) };
      if (payload.resource !== "actions") return state;
      const [page, ...logAsked] = state.logAsked;
      if (page === undefined || page === "stale") return { ...state, logAsked };
      return {
        ...state,
        logAsked,
        logRows: landPage(state.logRows, payload.rows, page),
        logCursor: payload.next_cursor,
      };
    }

    case "suggestion.offered":
      return { ...state, suggestion: frame.payload as unknown as SuggestionOfferedPayload };

    case "command.routed":
      // The user went on to something else, and the core has closed the offer.
      return {
        ...state,
        suggestion: null,
        conversation:
          frame.payload["route"] === "dictation"
            ? forgetDictated(state.conversation, String(frame.payload["command_id"]))
            : state.conversation,
      };

    case "provider.changed":
      return {
        ...state,
        provider: frame.payload as unknown as ProviderChangedPayload,
        providerProblem: "",
      };

    case "metrics.updated":
      return { ...state, usageCounted: state.usageCounted + 1 };

    case "actions.verified":
      return { ...state, logCheck: frame.payload as unknown as ActionsVerifiedPayload };

    case "error": {
      const { code, message, command_id } = frame.payload;
      // One that names a command is about that command, and not the switch.
      if (code === "provider_unavailable" && !command_id && typeof message === "string") {
        return { ...state, providerProblem: message };
      }
      if (typeof message !== "string") return state;
      if (code === "setting_refused") {
        const { [frame.corr_id ?? ""]: key, ...settingAsked } = state.settingAsked;
        if (key === undefined) return state;
        return {
          ...state,
          settingAsked,
          settingRefused: { ...state.settingRefused, [key]: message },
        };
      }
      if (code === "internal" && !command_id && state.data.waiting !== null) {
        return { ...state, data: { ...NO_DATA, problem: message } };
      }
      const conversation =
        code === "bad_query" ? state.conversation : said(state, frame, "problem", message);
      if (code !== "not_undoable" && code !== "bad_query") return { ...state, conversation };
      return {
        ...state,
        conversation,
        logNote: message,
        logAsked: code === "bad_query" ? state.logAsked.slice(1) : state.logAsked,
      };
    }

    case "reminder.fired":
      // The notification itself is a side effect and belongs to the app, not
      // to a reducer: what happens here is that the panel comes up with it.
      return { ...state, open: "tasks" };

    case "shutdown":
      // The core said it is going away, which is different from noticing that
      // it went: either way the orb must not say idle.
      return { ...state, view: "disconnected", confirmation: null, draft: null };

    default:
      return state;
  }
}

function said(
  state: SessionState,
  frame: UnknownFrame,
  kind: "scout" | "problem",
  text: unknown,
): Entry[] {
  if (typeof text !== "string" || text === "") return state.conversation;
  return add(state.conversation, { kind, id: frame.id, text });
}

/**
 * Whether a typed command may be sent right now.
 *
 * Not while a confirmation is up: F3 §6 is explicit that typing is not a
 * confirmation, and a command typed into the box while the Guard is waiting
 * would be a second request, not an answer to the first. The box stays open so
 * the user can see what is being asked.
 */
export function maySubmit(state: SessionState): boolean {
  return state.view !== "disconnected" && state.confirmation === null;
}

/** Whether an answer of this kind may be sent for the open confirmation. */
export function mayAnswer(state: SessionState, kind: ConfirmationKind): boolean {
  // The second half of "the buttons are exactly `accepts`" (F9 §6): the panel
  // offers what `accepts` names, and nothing else may be sent even if some
  // other part of the shell asks for it.
  return state.confirmation?.accepts.includes(kind) ?? false;
}

/**
 * Whether the first-run wizard should be in front of everything (T2.41).
 *
 * Three conditions, and each one is a bug that happened to somebody:
 *
 * - the core has answered (`setup !== null`), so an unanswered shell does not
 *   flash a wizard at a user who set Scout up months ago;
 * - something is actually outstanding, which the core decides -- the shell
 *   never works out for itself whether a key exists;
 * - no confirmation is open, because a Guard question is the one thing that
 *   outranks setup: it is about an action, and the action is waiting.
 */
export function setupIsOpen(state: SessionState): boolean {
  if (state.setup === null || state.confirmation !== null) {
    return false;
  }
  return state.setup.remaining.length > 0;
}

/** How far the current download has got, 0 to 1, across every model in the run. */
export function downloadFraction(state: SessionState): number {
  const progress = state.download;
  if (progress === null || progress.of < 1) {
    return 0;
  }
  const whole = progress.total_bytes > 0 ? progress.done_bytes / progress.total_bytes : 0;
  const before = progress.index - 1;
  return Math.min(1, (before + Math.min(1, whole)) / progress.of);
}
