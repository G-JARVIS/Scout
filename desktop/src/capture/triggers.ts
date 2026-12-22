// Turning hotkey events into capture messages (T1.1).
//
// The Rust side owns the key (`src-tauri/src/hotkey.rs`); this side owns the
// protocol. It builds `capture.start` and `capture.stop` frames and hands them
// to whatever sends frames — today nothing, because the IPC client is T1.25,
// which is why `send` is injected rather than imported.
//
// One rule lives here rather than in Rust: a capture that was never started
// must not be stopped. Windows can deliver a release for a press the shell
// never saw (the key was held while Scout started), and the core treats an
// unexpected `capture.stop` as a protocol error.

import { envelope, type CaptureStartMessage, type CaptureStopMessage } from "../ipc";

export const EVENT_CAPTURE_START = "scout://capture-start";
export const EVENT_CAPTURE_STOP = "scout://capture-stop";

export type CaptureTrigger = "hotkey" | "wake_word" | "ui";
export type StopReason = "hotkey_released" | "ui";

export interface StartPayload {
  trigger: CaptureTrigger;
  dictation: boolean;
}

export interface StopPayload {
  reason: StopReason;
}

/** Sends one frame to the core. Supplied by the IPC client (T1.25). */
export type SendFrame = (frame: CaptureStartMessage | CaptureStopMessage) => void;

/** Reads the hard-mute state the tray and the core agree on (T1.11). */
export type IsMuted = () => boolean;

export interface TriggerOptions {
  send: SendFrame;
  isMuted?: IsMuted;
}

/**
 * Keeps one capture in flight at a time and builds its frames.
 *
 * Deliberately not a hook or a store: it has to work before React mounts,
 * because a hotkey press can arrive while the window is still hidden.
 */
export class CaptureTriggers {
  private readonly send: SendFrame;
  private readonly isMuted: IsMuted;
  private active = false;

  constructor({ send, isMuted = () => false }: TriggerOptions) {
    this.send = send;
    this.isMuted = isMuted;
  }

  /** True while a capture the shell started is still open. */
  get capturing(): boolean {
    return this.active;
  }

  /**
   * Begin a capture, unless one is already open or the microphone is muted.
   *
   * Returns whether a frame was sent, so the caller can show why nothing
   * happened instead of appearing to ignore the key.
   */
  start(payload: StartPayload): boolean {
    if (this.active) return false;
    if (this.isMuted()) return false;

    this.active = true;
    this.send(envelope<CaptureStartMessage>("capture.start", payload));
    return true;
  }

  /** End the capture this shell started. A stray release sends nothing. */
  stop(payload: StopPayload): boolean {
    if (!this.active) return false;

    this.active = false;
    this.send(envelope<CaptureStopMessage>("capture.stop", payload));
    return true;
  }

  /**
   * Forget the capture without sending anything.
   *
   * For a core that went away mid-capture: the next press has to work, and the
   * core it reconnects to has no memory of the old one (a new launch means a
   * new token and a new port).
   */
  reset(): void {
    this.active = false;
  }
}

/** The shape Tauri delivers to an event listener. */
export interface TauriEvent<T> {
  payload: T;
}

export type Listen = <T>(
  event: string,
  handler: (event: TauriEvent<T>) => void,
) => Promise<() => void>;

/**
 * Subscribe to the shell's hotkey events.
 *
 * `listen` is injected for the same reason `send` is: tests, and a browser dev
 * server where no Tauri runtime exists at all.
 */
export async function attachTriggers(
  triggers: CaptureTriggers,
  listen: Listen,
): Promise<() => void> {
  const stopStart = await listen<StartPayload>(EVENT_CAPTURE_START, ({ payload }) => {
    triggers.start(payload);
  });
  const stopStop = await listen<StopPayload>(EVENT_CAPTURE_STOP, ({ payload }) => {
    triggers.stop(payload);
  });

  return () => {
    stopStart();
    stopStop();
  };
}
