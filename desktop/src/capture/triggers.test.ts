import { describe, expect, it, vi } from "vitest";

import {
  CaptureTriggers,
  EVENT_CAPTURE_START,
  EVENT_CAPTURE_STOP,
  attachTriggers,
  type Listen,
  type StartPayload,
  type StopPayload,
  type TauriEvent,
} from "./triggers";

const press: StartPayload = { trigger: "hotkey", dictation: false };
const release: StopPayload = { reason: "hotkey_released" };

function triggersWithSpy(isMuted = () => false) {
  const send = vi.fn();
  return { send, triggers: new CaptureTriggers({ send, isMuted }) };
}

describe("one capture at a time", () => {
  it("sends capture.start on the first press", () => {
    const { send, triggers } = triggersWithSpy();

    expect(triggers.start(press)).toBe(true);
    expect(send).toHaveBeenCalledTimes(1);
    expect(send.mock.calls[0]?.[0]).toMatchObject({
      type: "capture.start",
      payload: { trigger: "hotkey", dictation: false },
    });
    expect(triggers.capturing).toBe(true);
  });

  it("ignores a second press while a capture is open", () => {
    const { send, triggers } = triggersWithSpy();
    triggers.start(press);

    expect(triggers.start(press)).toBe(false);
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("sends capture.stop on release", () => {
    const { send, triggers } = triggersWithSpy();
    triggers.start(press);

    expect(triggers.stop(release)).toBe(true);
    expect(send.mock.calls[1]?.[0]).toMatchObject({
      type: "capture.stop",
      payload: { reason: "hotkey_released" },
    });
    expect(triggers.capturing).toBe(false);
  });

  it("never stops a capture it did not start", () => {
    const { send, triggers } = triggersWithSpy();

    expect(triggers.stop(release)).toBe(false);
    expect(send).not.toHaveBeenCalled();
  });

  it("allows press and release to repeat", () => {
    const { send, triggers } = triggersWithSpy();

    for (let round = 0; round < 3; round += 1) {
      expect(triggers.start(press)).toBe(true);
      expect(triggers.stop(release)).toBe(true);
    }
    expect(send).toHaveBeenCalledTimes(6);
  });
});

describe("mute", () => {
  it("opens no capture while the microphone is muted", () => {
    const { send, triggers } = triggersWithSpy(() => true);

    expect(triggers.start(press)).toBe(false);
    expect(send).not.toHaveBeenCalled();
    expect(triggers.capturing).toBe(false);
  });

  it("works again once unmuted", () => {
    let muted = true;
    const { send, triggers } = triggersWithSpy(() => muted);
    triggers.start(press);
    muted = false;

    expect(triggers.start(press)).toBe(true);
    expect(send).toHaveBeenCalledTimes(1);
  });
});

describe("reset", () => {
  it("clears a capture without telling the core", () => {
    const { send, triggers } = triggersWithSpy();
    triggers.start(press);

    triggers.reset();

    expect(triggers.capturing).toBe(false);
    expect(send).toHaveBeenCalledTimes(1);
  });
});

describe("attaching to the shell's events", () => {
  it("subscribes to both events and unsubscribes together", async () => {
    const handlers = new Map<string, (event: TauriEvent<unknown>) => void>();
    const unlisten = vi.fn();
    // Not wrapped in vi.fn: that loses the generic signature `attachTriggers`
    // expects, and the handler map below is the assertion anyway.
    const listen = (<T,>(
      event: string,
      handler: (event: TauriEvent<T>) => void,
    ): Promise<() => void> => {
      handlers.set(event, handler as (event: TauriEvent<unknown>) => void);
      return Promise.resolve(unlisten);
    }) satisfies Listen;

    const { send, triggers } = triggersWithSpy();
    const detach = await attachTriggers(triggers, listen);

    expect([...handlers.keys()].sort()).toEqual([EVENT_CAPTURE_START, EVENT_CAPTURE_STOP].sort());

    handlers.get(EVENT_CAPTURE_START)?.({ payload: press });
    handlers.get(EVENT_CAPTURE_STOP)?.({ payload: release });

    expect(send).toHaveBeenCalledTimes(2);

    detach();
    expect(unlisten).toHaveBeenCalledTimes(2);
  });
});
