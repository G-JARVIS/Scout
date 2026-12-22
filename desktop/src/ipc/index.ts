// The shell's side of the IPC protocol.
//
// The types come from `generated.ts`, which is produced from the core's
// Pydantic models; this file holds only what cannot be generated: making an
// envelope, and narrowing an incoming frame before anything reads its payload.
//
// Nothing here trusts the socket. The core validates every frame it receives,
// and the shell does the same in the other direction: `05-ipc-protocol.md`
// says typed JSON validated on *both* sides.

import {
  CLOSE_CODES,
  PROTOCOL_VERSION,
  type EnvelopeBase,
  type Message,
  type ToCoreMessage,
  type ToShellMessage,
} from "./generated";

export * from "./generated";

/** The frame shape before it has been narrowed to a known message. */
export interface UnknownFrame extends EnvelopeBase {
  type: string;
  payload: Record<string, unknown>;
}

/** Build an envelope for a message the shell is sending. */
export function envelope<T extends ToCoreMessage>(
  type: T["type"],
  payload: T["payload"],
  corrId: string | null = null,
): T {
  return {
    protocol: PROTOCOL_VERSION,
    id: crypto.randomUUID(),
    ts: new Date().toISOString(),
    type,
    corr_id: corrId,
    payload,
  } as T;
}

/** True when a parsed frame has the envelope every message must have. */
export function isFrame(value: unknown): value is UnknownFrame {
  if (typeof value !== "object" || value === null) return false;
  // Indexed access throughout: `noUncheckedIndexedAccess` and TS4111 both
  // insist that a key read off an unknown object is read as a key.
  const frame = value as Record<string, unknown>;
  return (
    typeof frame["protocol"] === "string" &&
    typeof frame["id"] === "string" &&
    typeof frame["ts"] === "string" &&
    typeof frame["type"] === "string" &&
    (frame["corr_id"] === null || typeof frame["corr_id"] === "string") &&
    typeof frame["payload"] === "object" &&
    frame["payload"] !== null
  );
}

/**
 * Narrow a frame to one message type.
 *
 * The payload itself is not re-validated field by field here: the core is the
 * only writer of core-to-shell frames, and it validates on the way out. What
 * this guards against is a frame arriving for a message the shell does not
 * handle, which must be ignored rather than read.
 */
export function isMessage<T extends ToShellMessage["type"]>(
  frame: UnknownFrame,
  type: T,
): frame is Extract<ToShellMessage, { type: T }> & UnknownFrame {
  return frame.type === type;
}

/** The major version both sides must agree on. */
export function protocolMajor(version: string): number | null {
  const match = /^(\d+)\.(\d+)$/.exec(version);
  return match?.[1] === undefined ? null : Number(match[1]);
}

export function isProtocolCompatible(version: string): boolean {
  const theirs = protocolMajor(version);
  const ours = protocolMajor(PROTOCOL_VERSION);
  return theirs !== null && theirs === ours;
}

export { CLOSE_CODES, PROTOCOL_VERSION };
export type { Message, ToCoreMessage, ToShellMessage };
