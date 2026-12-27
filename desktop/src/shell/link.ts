// What the root component is allowed to do with the core (T1.26, T1.28).
//
// Two methods: send a message, and hear what arrives. The supervisor behind it
// owns the socket, the token and the restarts, and none of that is reachable
// from a component -- which is the point. A component that could reconnect
// could also reconnect with a token it kept.

import type { UnknownFrame } from "../ipc";
import type { ToCoreMessage } from "../ipc/generated";
import type { Status, Supervisor } from "../core/supervisor";

export interface CoreLink {
  /** Returns the frame's id, or nothing when there is no core to send it to. */
  send<T extends ToCoreMessage>(type: T["type"], payload: T["payload"]): string | undefined;
  /** Hear every frame. Returns an unsubscribe function. */
  onFrame(handler: (frame: UnknownFrame) => void): () => void;
  /** Hear whether the core is there. Returns an unsubscribe function. */
  onStatus(handler: (status: Status) => void): () => void;
}

/**
 * A link backed by the supervisor.
 *
 * The supervisor is given this object's `deliver` and `report` as its handlers,
 * so a frame that arrives before anything has subscribed is dropped rather than
 * queued: the shell asks the core for what it needs when it connects, and a
 * queue of stale orb states is worse than none.
 */
export class SupervisorLink implements CoreLink {
  private readonly frameHandlers = new Set<(frame: UnknownFrame) => void>();
  private readonly statusHandlers = new Set<(status: Status) => void>();
  private supervisor: Supervisor | null = null;

  /** Give the link its supervisor once both exist. */
  attach(supervisor: Supervisor): void {
    this.supervisor = supervisor;
  }

  deliver = (frame: UnknownFrame): void => {
    for (const handler of this.frameHandlers) handler(frame);
  };

  report = (status: Status): void => {
    for (const handler of this.statusHandlers) handler(status);
  };

  send<T extends ToCoreMessage>(type: T["type"], payload: T["payload"]): string | undefined {
    return this.supervisor?.send(type, payload);
  }

  onFrame(handler: (frame: UnknownFrame) => void): () => void {
    this.frameHandlers.add(handler);
    return () => this.frameHandlers.delete(handler);
  }

  onStatus(handler: (status: Status) => void): () => void {
    this.statusHandlers.add(handler);
    return () => this.statusHandlers.delete(handler);
  }
}
