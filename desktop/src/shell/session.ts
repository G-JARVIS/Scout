// What the shell knows, and how a frame changes it (T1.26, T1.27).
//
// A reducer rather than state spread through components, for one reason: it can
// be tested against real frames with no DOM. The rules it carries -- which
// confirmation is open, whether the orb may show idle -- are the ones F9 calls
// Guard guarantees, and a rule inside a component is a rule nobody can see.

import type { UnknownFrame } from "../ipc";
import type {
  ConfirmationKind,
  ConfirmationRequestedPayload,
  StateChangedPayload,
} from "../ipc/generated";
import type { OrbView } from "../orb/state";

export interface SessionState {
  view: OrbView;
  level: number;
  /** The confirmation the user is being asked about, if any. */
  confirmation: ConfirmationRequestedPayload | null;
  /** True when the microphone is muted (F4, T1.11). */
  muted: boolean;
  /** The last partial transcript, for the caption under the orb. */
  partial: string;
}

export const INITIAL: SessionState = {
  view: "disconnected",
  level: 0,
  confirmation: null,
  muted: false,
  partial: "",
};

export type Action =
  | { kind: "connected"; muted: boolean }
  | { kind: "disconnected" }
  | { kind: "frame"; frame: UnknownFrame }
  | { kind: "answered" };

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
      return { ...state, view: "idle", level: 0, muted: action.muted };

    case "disconnected":
      // F9 §4.5: a dead core must not look like a resting one. The pending
      // confirmation goes with it -- answering a core that is gone is not
      // possible, and leaving the panel up invites exactly that.
      return { ...state, view: "disconnected", level: 0, confirmation: null, partial: "" };

    case "answered":
      return { ...state, confirmation: null };

    case "frame":
      return fromFrame(state, action.frame);
  }
}

function fromFrame(state: SessionState, frame: UnknownFrame): SessionState {
  switch (frame.type) {
    case "state.changed": {
      const payload = frame.payload as unknown as StateChangedPayload;
      return {
        ...state,
        view: payload.state,
        level: payload.level ?? 0,
        // A state change away from confirming means the core stopped waiting.
        confirmation: payload.state === "confirming" ? state.confirmation : null,
      };
    }

    case "confirmation.requested": {
      const payload = frame.payload as unknown as ConfirmationRequestedPayload;
      return { ...state, confirmation: payload, view: "confirming" };
    }

    case "transcript.partial": {
      const text = frame.payload["text"];
      return { ...state, partial: typeof text === "string" ? text : state.partial };
    }

    case "transcript.final":
      return { ...state, partial: "" };

    case "settings.changed": {
      // The protocol has no core-to-shell message for the microphone state:
      // `hello.ok` carries `muted` at connect and `mic.mute` goes the other
      // way, so a mute the core decided on its own would never reach the orb.
      // Recorded as an open question in `05-ipc-protocol.md`; until it is
      // answered, a settings change is the only signal there is.
      if (frame.payload["key"] === "mic.muted") {
        const value = frame.payload["value"];
        return { ...state, muted: typeof value === "boolean" ? value : state.muted };
      }
      return state;
    }

    case "shutdown":
      // The core said it is going away, which is different from noticing that
      // it went: either way the orb must not say idle.
      return { ...state, view: "disconnected", confirmation: null };

    default:
      return state;
  }
}

/** Whether an answer of this kind may be sent for the open confirmation. */
export function mayAnswer(state: SessionState, kind: ConfirmationKind): boolean {
  // The second half of "the buttons are exactly `accepts`" (F9 §6): the panel
  // offers what `accepts` names, and nothing else may be sent even if some
  // other part of the shell asks for it.
  return state.confirmation?.accepts.includes(kind) ?? false;
}
