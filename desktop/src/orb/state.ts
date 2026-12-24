// What the orb shows, and when (T1.26).
//
// F9 §4: the orb reflects `state.changed`, and §12 leaves two things open that
// this file has to settle to exist at all.
//
// **The eighth state.** F9 §4.5 says a dropped connection must not look like
// idle -- "a dead core must not look like a resting one" -- and §12 asks
// whether that is a local state or a protocol one. It is local here: the core
// cannot send a frame saying it is gone, so only the shell can know.
//
// **The visual language.** F9 §12 says the seven states need one before the UI
// can be reviewed, and this is not that decision: the mapping below is a
// placeholder with distinct hues and one documented rule -- motion only while
// something is happening -- so the states are distinguishable in tests and in
// review. The colours are expected to change.

import type { OrbState } from "../ipc/generated";

/** Every state the orb can be in: the protocol's seven plus the local one. */
export type OrbView = OrbState | "disconnected";

export const ORB_VIEWS: readonly OrbView[] = [
  "idle",
  "listening",
  "transcribing",
  "thinking",
  "confirming",
  "acting",
  "speaking",
  "disconnected",
] as const;

/** How one state looks and what it says. */
export interface Appearance {
  /** A stable name for tests and CSS, never shown to the user. */
  readonly token: OrbView;
  /** What a screen reader announces, and the tooltip. */
  readonly label: string;
  readonly colour: string;
  /** Whether the orb animates. Motion means Scout is doing something. */
  readonly animated: boolean;
  /** Whether clicks pass through to the window underneath (F9 §4.2). */
  readonly clickThrough: boolean;
}

const APPEARANCES: Record<OrbView, Appearance> = {
  idle: {
    token: "idle",
    label: "Scout is idle",
    colour: "#3f4350",
    animated: false,
    clickThrough: true,
  },
  listening: {
    token: "listening",
    label: "Scout is listening",
    colour: "#2f81f7",
    animated: true,
    clickThrough: false,
  },
  transcribing: {
    token: "transcribing",
    label: "Scout is working out what you said",
    colour: "#38a8a0",
    animated: true,
    clickThrough: false,
  },
  thinking: {
    token: "thinking",
    label: "Scout is thinking",
    colour: "#8957e5",
    animated: true,
    clickThrough: false,
  },
  confirming: {
    token: "confirming",
    label: "Scout is waiting for your answer",
    colour: "#d29922",
    animated: false,
    clickThrough: false,
  },
  acting: {
    token: "acting",
    label: "Scout is doing it",
    colour: "#2da44e",
    animated: true,
    clickThrough: false,
  },
  speaking: {
    token: "speaking",
    label: "Scout is speaking",
    colour: "#1f6feb",
    animated: true,
    clickThrough: false,
  },
  disconnected: {
    token: "disconnected",
    label: "Scout is not running",
    colour: "#8b1a1a",
    animated: false,
    // Not click-through: this is the one state the user may need to click.
    clickThrough: false,
  },
};

/** The appearance for a state. */
export function appearanceFor(view: OrbView): Appearance {
  return APPEARANCES[view];
}

/**
 * The microphone level to draw, from what the core sent.
 *
 * The level is only meaningful while listening: a level left over from the
 * last capture would make a thinking orb pulse as though it were still
 * hearing something.
 */
export function levelFor(view: OrbView, level: number | null): number {
  if (view !== "listening" || level === null) return 0;
  if (Number.isNaN(level)) return 0;
  return Math.min(1, Math.max(0, level));
}

/** The diameter in pixels for a level, so the orb breathes with the voice. */
export function diameterFor(level: number, base = 56, growth = 16): number {
  return Math.round(base + growth * level);
}

/**
 * Whether a state change is worth redrawing for.
 *
 * `state.changed` arrives with every level sample while listening, and F9 §10
 * gives the orb 50 ms to react; re-rendering for a level that moved by a
 * hundredth spends that budget on nothing anyone can see.
 */
export function worthRedrawing(
  current: { view: OrbView; level: number },
  next: { view: OrbView; level: number },
): boolean {
  return next.view !== current.view || Math.abs(next.level - current.level) >= 0.02;
}
