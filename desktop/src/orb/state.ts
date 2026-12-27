// The states Scout can be in, and what each is called (F9 §4).
//
// Seven come from the core. The eighth is this side's own: a core that is gone
// cannot say so, and must not look like a resting one. How each one looks is in
// `motion.ts`.

import type { OrbState } from "../ipc/generated";

export type OrbView = OrbState | "disconnected";

const NAMES: Record<OrbView, string> = {
  idle: "Scout is ready",
  listening: "Scout is listening",
  transcribing: "Scout is working out what you said",
  thinking: "Scout is thinking",
  confirming: "Scout is waiting for your answer",
  acting: "Scout is doing it",
  speaking: "Scout is speaking",
  disconnected: "Scout is not running",
};

export const ORB_VIEWS = Object.keys(NAMES) as readonly OrbView[];

/** What the state is called, on screen and by a screen reader. */
export function nameOf(view: OrbView): string {
  return NAMES[view];
}
