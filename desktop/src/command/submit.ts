// What may be submitted from the command box (T1.9).
//
// F3 §4.5: text over 2000 characters is refused by the box "before the frame
// is built", and the core refuses it a second time because "the protocol does
// not trust the shell's own validation". Both halves matter, and this file is
// the first one -- kept apart from the component so the rule can be tested
// without rendering anything, and so it reads as a rule rather than as an
// input attribute.
//
// The rule F3 §6 states and this file cannot enforce: **typing is not a
// confirmation.** A T2 action requested by typed command still needs its own
// confirmation step; "they typed it, so they meant it" is exactly the
// reasoning that makes a pasted instruction dangerous. That belongs to the
// Guard, in the core, and the box must not grow a shortcut around it.

import type { CommandSubmitPayload } from "../ipc/generated";

/** `05-ipc-protocol.md`: `command.submit` carries 1 to 2000 characters. */
export const MAX_LENGTH = 2000;

export interface Refusal {
  ok: false;
  reason: string;
  count?: number;
}

export interface Accepted {
  ok: true;
  payload: CommandSubmitPayload;
}

export type Checked = Accepted | Refusal;

/**
 * Check what the user typed, and build the frame's payload if it passes.
 *
 * Args:
 *   text: Exactly what is in the box, untrimmed -- the trim happens here so
 *     that a box holding only spaces is empty rather than one character long.
 *   sessionId: The session this continues, or null to start a new one
 *     (F3 §4.2). Null is a real value here, not a missing one.
 */
export function checkSubmission(text: string, sessionId: string | null): Checked {
  const trimmed = text.trim();

  if (trimmed === "") {
    // AC4: Enter on an empty box sends nothing. Not an error to show -- the
    // user knows the box is empty.
    return { ok: false, reason: "" };
  }

  if (trimmed.length > MAX_LENGTH) {
    // AC5: the count is shown, because "too long" without a number leaves the
    // user guessing how much to cut.
    return {
      ok: false,
      reason: `${String(trimmed.length)} characters; the limit is ${String(MAX_LENGTH)}`,
      count: trimmed.length,
    };
  }

  return { ok: true, payload: { text: trimmed, session_id: sessionId } };
}
