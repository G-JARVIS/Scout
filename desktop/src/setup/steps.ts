// Which setup step comes next (07-quality.md §12, T2.41).
//
// Its own file because it is the part worth testing on its own, and because it
// is where §12's six screens meet the core's three answerable steps.
//
// The core can tell that a name is missing, that no provider is chosen and
// that a model is not installed. It cannot tell whether the user has tried the
// hotkey, read the privacy screen or run the demo: a hotkey always has a value
// and the other two leave no trace. So those three screens are advanced by the
// click on them, and the other three by the core saying they are done. A first
// version keyed the hotkey screen to the name step, which meant it was already
// "finished" the moment a name was entered and the screen was skipped -- which
// is what the shell's tests caught.

import type { SetupStatusPayload } from "../ipc/generated";

export type SetupStep = "name" | "hotkey" | "provider" | "models" | "privacy" | "demo";

/** The screens, in the order §12 puts them. */
export const ORDER: readonly SetupStep[] = [
  "name",
  "hotkey",
  "provider",
  "models",
  "privacy",
  "demo",
];

/** The ones the core can see the state of, and so can say are finished. */
const ANSWERABLE: readonly SetupStep[] = ["name", "provider", "models"];

export const LABELS: Record<SetupStep, string> = {
  name: "You",
  hotkey: "Hotkey and microphone",
  provider: "Model",
  models: "Downloads",
  privacy: "Privacy",
  demo: "Try it",
};

/** True when this screen is one the core reports on. */
export function answerable(step: SetupStep): boolean {
  return ANSWERABLE.includes(step);
}

/** True when the core says this screen's step is still outstanding. */
export function isOutstanding(status: SetupStatusPayload, step: SetupStep): boolean {
  return (status.remaining as readonly string[]).includes(step);
}

/**
 * Which screen the wizard opens on.
 *
 * The first answerable step the core says is missing, so a user who got
 * half-way and closed the window comes back to where they were rather than to
 * the start. A screen the core cannot see is not a place to resume at: they
 * have already been past it.
 */
export function firstStep(status: SetupStatusPayload): SetupStep {
  for (const step of ORDER) {
    if (answerable(step) && isOutstanding(status, step)) {
      return step;
    }
  }
  return "privacy";
}

/** The next screen in §12's order. The last one stays put. */
export function next(step: SetupStep): SetupStep {
  const at = ORDER.indexOf(step);
  return ORDER[Math.min(at + 1, ORDER.length - 1)] ?? "demo";
}
