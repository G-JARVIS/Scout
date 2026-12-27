// Tests for what the shell knows (T1.26).
//
// Real frames, no DOM. The interesting cases are the ones where the orb must
// not show idle, because that is F9's actual requirement: a user has to be able
// to tell a listening Scout from a dead one.

import { describe, expect, it } from "vitest";

import type { UnknownFrame } from "../ipc";
import { INITIAL, mayAnswer, reduce, type SessionState } from "./session";

function frame(type: string, payload: Record<string, unknown>): UnknownFrame {
  return {
    protocol: "1.0",
    id: crypto.randomUUID(),
    ts: new Date().toISOString(),
    corr_id: null,
    type,
    payload,
  };
}

function connected(): SessionState {
  return reduce(INITIAL, { kind: "connected" });
}

function after(state: SessionState, type: string, payload: Record<string, unknown>): SessionState {
  return reduce(state, { kind: "frame", frame: frame(type, payload) });
}

describe("the orb's state", () => {
  it("starts disconnected, not idle", () => {
    // Before the handshake there is no core, and the orb should say so.
    expect(INITIAL.view).toBe("disconnected");
  });

  it("follows state.changed", () => {
    const state = after(connected(), "state.changed", { state: "listening", level: 0.4 });

    expect(state.view).toBe("listening");
  });

  it("does not change for a level, which is the orb's", () => {
    const listening = after(connected(), "state.changed", {
      state: "listening",
      level: 0.4,
      session_id: null,
    });

    const louder = { state: "listening", level: 0.7, session_id: null };
    expect(after(listening, "state.changed", louder)).toBe(listening);
  });

  it("goes back to disconnected when the core goes away", () => {
    const state = reduce(connected(), { kind: "disconnected" });

    expect(state.view).toBe("disconnected");
  });

  it("shows disconnected when the core says it is shutting down", () => {
    const state = after(connected(), "shutdown", { reason: "user" });

    expect(state.view).toBe("disconnected");
  });

  it("ignores a message it does not know rather than blanking", () => {
    // The protocol grows; a shell one version behind should keep showing an orb.
    const listening = after(connected(), "state.changed", { state: "listening", level: 0.5 });

    const state = after(listening, "something.new", { whatever: true });

    expect(state.view).toBe("listening");
  });
});

describe("the confirmation panel", () => {
  const request = {
    confirmation_id: "c1",
    command_id: "d1",
    plugin_id: "system",
    tool: "shutdown",
    summary: "Shut down the computer",
    risk_tier: 3,
    accepts: ["click", "typed"],
    args_preview: {},
    untrusted: false,
    reason: null,
  };

  it("opens when the core asks", () => {
    const state = after(connected(), "confirmation.requested", request);

    expect(state.confirmation?.summary).toBe("Shut down the computer");
    expect(state.view).toBe("confirming");
  });

  it("closes when the core moves on", () => {
    const asked = after(connected(), "confirmation.requested", request);

    const state = after(asked, "state.changed", { state: "idle", level: null });

    expect(state.confirmation).toBeNull();
  });

  it("closes when the core goes away", () => {
    // Answering a core that is gone is not possible, and leaving the panel up
    // invites exactly that.
    const asked = after(connected(), "confirmation.requested", request);

    const state = reduce(asked, { kind: "disconnected" });

    expect(state.confirmation).toBeNull();
  });

  it("allows only the kinds accepts names", () => {
    const asked = after(connected(), "confirmation.requested", request);

    expect(mayAnswer(asked, "click")).toBe(true);
    expect(mayAnswer(asked, "typed")).toBe(true);
    expect(mayAnswer(asked, "voice")).toBe(false);
  });

  it("allows nothing when there is no confirmation open", () => {
    expect(mayAnswer(connected(), "click")).toBe(false);
  });
});

describe("the caption", () => {
  it("shows what has been heard so far", () => {
    const state = after(connected(), "transcript.partial", {
      session_id: "s1",
      text: "open chrome",
    });

    expect(state.partial).toBe("open chrome");
  });

  it("clears when the transcript is final", () => {
    const partial = after(connected(), "transcript.partial", { session_id: "s1", text: "open ch" });

    const state = after(partial, "transcript.final", { session_id: "s1", text: "open chrome" });

    expect(state.partial).toBe("");
  });
});

describe("the conversation", () => {
  const did = { action_id: "a1", command_id: "c1", seq: 1, plugin_id: "system" };

  it("holds what was said, answered and done, in order", () => {
    let state = after(connected(), "transcript.final", { command_id: "c1", text: "volume 30" });
    state = after(state, "action.started", {
      ...did,
      tool: "set_volume",
      args: { percent: 30 },
      risk_tier: 1,
    });
    state = after(state, "action.finished", {
      action_id: "a1",
      status: "ok",
      confirmation: "none",
      undoable: true,
      error: null,
    });
    state = after(state, "reply.text", { command_id: "c1", text: "The volume is at 30." });

    expect(state.conversation.map((entry) => entry.kind)).toEqual(["you", "did", "scout"]);
    expect(state.conversation[1]).toMatchObject({ row: { status: "ok", undoable: true } });
  });

  it("does not keep what was dictated", () => {
    const heard = after(connected(), "transcript.final", { command_id: "c1", text: "dear sir" });

    const routed = after(heard, "command.routed", { command_id: "c1", route: "dictation" });

    expect(routed.conversation).toEqual([]);
  });

  it("says a problem that nothing else shows, and leaves the others where they are shown", () => {
    const error = (code: string): SessionState =>
      after(connected(), "error", { code, message: "It could not be done.", command_id: null });

    expect(error("mic_unavailable").conversation).toMatchObject([{ kind: "problem" }]);
    for (const code of ["setting_refused", "provider_unavailable", "bad_query"]) {
      expect(error(code).conversation).toEqual([]);
    }
  });

  it("has nothing left running when the core goes", () => {
    const running = after(connected(), "action.started", {
      ...did,
      tool: "open_app",
      args: {},
      risk_tier: 1,
    });

    expect(reduce(running, { kind: "disconnected" }).conversation).toEqual([]);
  });

  it("does not grow for ever", () => {
    let state = connected();
    for (let index = 0; index < 250; index += 1) {
      state = after(state, "reply.text", { command_id: "c1", text: String(index) });
    }
    expect(state.conversation).toHaveLength(200);
    expect(state.conversation.at(-1)).toMatchObject({ text: "249" });
  });
});

describe("the microphone state", () => {
  it("follows a settings change", () => {
    const state = after(connected(), "settings.changed", { key: "mic.muted", value: true });

    expect(state.muted).toBe(true);
  });

  it("ignores a settings change about something else", () => {
    const state = after(connected(), "settings.changed", { key: "language", value: "hi-IN" });

    expect(state.muted).toBe(false);
  });
});

describe("a draft beside the question (T2.38)", () => {
  const asking = {
    confirmation_id: "c9",
    command_id: "d9",
    plugin_id: "drafts",
    tool: "write_draft",
    summary: "Put a draft on the clipboard",
    risk_tier: 2,
    accepts: ["click"],
    args_preview: { text: "***" },
    untrusted: false,
    reason: null,
  };
  const ready = { confirmation_id: "c9", text: "Dear Professor,", destination: "clipboard" };

  it("is held while its question is open", () => {
    const asked = after(connected(), "confirmation.requested", asking);

    const state = after(asked, "draft.ready", ready);

    expect(state.draft?.text).toBe("Dear Professor,");
  });

  it("is dropped the moment the question is answered", () => {
    // A draft kept after the answer is a copy of the user's mail that nobody
    // asked the shell to keep (F13 §7).
    const asked = after(connected(), "confirmation.requested", asking);
    const held = after(asked, "draft.ready", ready);

    const state = reduce(held, { kind: "answered" });

    expect(state.draft).toBeNull();
    expect(state.confirmation).toBeNull();
  });

  it("is ignored when it names a question that is not open", () => {
    // Late, or for a confirmation that has already been answered. Showing it
    // would put one draft under another draft's question.
    const asked = after(connected(), "confirmation.requested", asking);

    const state = after(asked, "draft.ready", { ...ready, confirmation_id: "c-other" });

    expect(state.draft).toBeNull();
  });

  it("does not survive the next question", () => {
    const held = after(after(connected(), "confirmation.requested", asking), "draft.ready", ready);

    const state = after(held, "confirmation.requested", { ...asking, confirmation_id: "c10" });

    expect(state.draft).toBeNull();
  });

  it("goes when the core moves on or goes away", () => {
    const held = after(after(connected(), "confirmation.requested", asking), "draft.ready", ready);

    expect(after(held, "state.changed", { state: "idle", level: null }).draft).toBeNull();
    expect(reduce(held, { kind: "disconnected" }).draft).toBeNull();
  });
});
