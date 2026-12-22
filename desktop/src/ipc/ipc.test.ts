import { describe, expect, it } from "vitest";

import {
  CLOSE_CODES,
  PROTOCOL_VERSION,
  envelope,
  isFrame,
  isMessage,
  isProtocolCompatible,
  protocolMajor,
  type CaptureStartMessage,
  type StateChangedMessage,
} from "./index";

describe("the envelope", () => {
  it("carries every field the protocol requires", () => {
    const message = envelope<CaptureStartMessage>("capture.start", {
      trigger: "hotkey",
      dictation: false,
    });

    expect(Object.keys(message).sort()).toEqual(
      ["corr_id", "id", "payload", "protocol", "ts", "type"].sort(),
    );
    expect(message.protocol).toBe(PROTOCOL_VERSION);
    expect(message.corr_id).toBeNull();
    expect(message.ts.endsWith("Z")).toBe(true);
  });

  it("answers a message by its id", () => {
    const message = envelope<CaptureStartMessage>(
      "capture.start",
      { trigger: "ui", dictation: true },
      "0f4b2a2e-0000-4000-8000-000000000000",
    );

    expect(message.corr_id).toBe("0f4b2a2e-0000-4000-8000-000000000000");
  });
});

describe("narrowing an incoming frame", () => {
  const raw: unknown = {
    protocol: "1.0",
    id: "11111111-0000-4000-8000-000000000000",
    ts: "2026-12-21T09:14:03.002Z",
    type: "state.changed",
    corr_id: null,
    payload: { state: "listening", session_id: null, level: 0.42 },
  };

  it("accepts a well-formed frame", () => {
    expect(isFrame(raw)).toBe(true);
  });

  it.each([
    ["not an object", 42],
    ["null", null],
    ["a frame with no type", { protocol: "1.0", id: "x", ts: "t", corr_id: null, payload: {} }],
    [
      "a frame whose payload is null",
      { protocol: "1.0", id: "x", ts: "t", type: "pong", corr_id: null, payload: null },
    ],
  ])("rejects %s", (_name, value) => {
    expect(isFrame(value)).toBe(false);
  });

  it("narrows to the message the shell asked for", () => {
    if (!isFrame(raw)) throw new Error("the fixture must be a frame");
    if (!isMessage(raw, "state.changed")) throw new Error("the fixture must be state.changed");

    const narrowed: StateChangedMessage = raw;
    expect(narrowed.payload.state).toBe("listening");
    expect(narrowed.payload.level).toBe(0.42);
  });

  it("does not narrow a different message", () => {
    if (!isFrame(raw)) throw new Error("the fixture must be a frame");
    expect(isMessage(raw, "reply.text")).toBe(false);
  });
});

describe("protocol versions", () => {
  it("reads the major version", () => {
    expect(protocolMajor("1.0")).toBe(1);
    expect(protocolMajor("12.7")).toBe(12);
  });

  it.each(["1", "1.x", "", "one.zero", "1.0.0"])("refuses %o", (version) => {
    expect(protocolMajor(version)).toBeNull();
    expect(isProtocolCompatible(version)).toBe(false);
  });

  it("matches its own version", () => {
    expect(isProtocolCompatible(PROTOCOL_VERSION)).toBe(true);
  });
});

describe("close codes", () => {
  it("are the ones in the spec", () => {
    expect(CLOSE_CODES).toEqual({
      BAD_TOKEN: 4401,
      HANDSHAKE_TIMEOUT: 4408,
      ALREADY_CONNECTED: 4409,
      FRAME_TOO_LARGE: 4413,
      PROTOCOL_MISMATCH: 4426,
      SHUTTING_DOWN: 1001,
    });
  });
});
