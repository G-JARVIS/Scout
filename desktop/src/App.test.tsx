// Tests for the shell root: the orb driven by frames, and the confirmation
// round trip (F9 AC1, AC5, AC8).
//
// A fake link rather than a socket. The real socket has its own tests on both
// sides; what is left to check here is that a frame arriving turns into
// something on screen, and that an answer leaves in the right shape.

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, test, vi } from "vitest";

import App from "./App";
import { SETTLE_MS } from "./confirm/ConfirmationPanel";
import type { UnknownFrame } from "./ipc";
import type { CoreLink } from "./shell/link";
import type { Status } from "./core/supervisor";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

function allow(): void {
  act(() => {
    vi.advanceTimersByTime(SETTLE_MS);
  });
  act(() => {
    screen.getByTestId("yes").click();
  });
}

function fakeLink() {
  const frames: ((frame: UnknownFrame) => void)[] = [];
  const statuses: ((status: Status) => void)[] = [];
  const sent: { type: string; payload: unknown }[] = [];

  const link: CoreLink = {
    send: (type, payload) => {
      sent.push({ type, payload });
      return undefined;
    },
    onFrame: (handler) => {
      frames.push(handler);
      return () => frames.splice(frames.indexOf(handler), 1);
    },
    onStatus: (handler) => {
      statuses.push(handler);
      return () => statuses.splice(statuses.indexOf(handler), 1);
    },
  };

  return {
    link,
    sent,
    deliver(type: string, payload: Record<string, unknown>) {
      act(() => {
        for (const handler of frames) {
          handler({
            protocol: "1.0",
            id: crypto.randomUUID(),
            ts: new Date().toISOString(),
            corr_id: null,
            type,
            payload,
          });
        }
      });
    },
    report(status: Status) {
      act(() => {
        for (const handler of statuses) handler(status);
      });
    },
  };
}

test("renders the shell root", () => {
  render(<App />);
  expect(screen.getByTestId("scout-root")).toBeDefined();
});

describe("AC8: with no core", () => {
  it("shows that nothing is running, not an idle orb", () => {
    render(<App />);

    expect(screen.getByTestId("state")).toHaveProperty("dataset.state", "disconnected");
  });

  it("goes back to it when the core stops", () => {
    const core = fakeLink();
    render(<App link={core.link} />);
    core.report({ state: "running", port: 1 });
    core.deliver("state.changed", { state: "listening", level: 0.3, session_id: null });

    core.report({ state: "restarting", attempt: 1 });

    expect(screen.getByTestId("state")).toHaveProperty("dataset.state", "disconnected");
  });
});

describe("AC1: a capture opens", () => {
  it("shows listening", () => {
    const core = fakeLink();
    render(<App link={core.link} />);
    core.report({ state: "running", port: 1 });

    core.deliver("state.changed", { state: "listening", level: 0.6, session_id: null });

    expect(screen.getByTestId("state")).toHaveProperty("dataset.state", "listening");
  });

  it("shows what has been heard so far", () => {
    const core = fakeLink();
    render(<App link={core.link} />);
    core.report({ state: "running", port: 1 });

    core.deliver("transcript.partial", { session_id: "s1", text: "open chrome" });

    expect(screen.getByTestId("caption").textContent).toBe("open chrome");
  });
});

describe("AC5: a confirmation round trip", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  const request = {
    confirmation_id: "c-1",
    command_id: "d-1",
    plugin_id: "system",
    tool: "set_volume",
    summary: "Set the volume to 30%",
    risk_tier: 2,
    accepts: ["click", "voice"],
    args_preview: { percent: 30 },
    untrusted: false,
    reason: null,
  };

  it("opens the panel and sends the answer", () => {
    const core = fakeLink();
    render(<App link={core.link} />);
    core.report({ state: "running", port: 1 });
    core.deliver("confirmation.requested", request);

    allow();

    expect(core.sent).toEqual([
      {
        type: "confirmation.answered",
        payload: {
          confirmation_id: "c-1",
          granted: true,
          kind: "click",
          typed_text: null,
        },
      },
    ]);
  });

  it("closes the panel once answered", () => {
    const core = fakeLink();
    render(<App link={core.link} />);
    core.report({ state: "running", port: 1 });
    core.deliver("confirmation.requested", request);

    act(() => {
      screen.getByTestId("no").click();
    });

    expect(screen.queryByTestId("summary")).toBeNull();
  });

  it("sends nothing for a kind accepts does not name", () => {
    // Belt and braces with the panel's own rule: a voice answer to a T3
    // request must not leave the shell even if something else asks it to.
    const core = fakeLink();
    render(<App link={core.link} />);
    core.report({ state: "running", port: 1 });
    core.deliver("confirmation.requested", { ...request, risk_tier: 3, accepts: ["click"] });

    allow();

    expect(core.sent.map((message) => message.payload)).toEqual([
      { confirmation_id: "c-1", granted: true, kind: "click", typed_text: null },
    ]);
  });
});

describe("unsubscribing", () => {
  it("stops listening when the root goes away", () => {
    // A handler left behind would be a component rendering after it unmounted,
    // which React reports as an error rather than ignoring.
    const core = fakeLink();
    const view = render(<App link={core.link} />);
    core.report({ state: "running", port: 1 });

    view.unmount();
    const warn = vi.spyOn(console, "error");
    core.deliver("state.changed", { state: "acting", level: null, session_id: null });

    expect(warn).not.toHaveBeenCalled();
  });
});

describe("plugins (F10 §4.3, T2.3)", () => {
  it("answers the approval with the set that was on screen", () => {
    const core = fakeLink();
    render(<App link={core.link} />);
    core.report({ state: "running", port: 1 });
    const requestId = crypto.randomUUID();
    core.deliver("plugins.listed", {
      plugins: [
        {
          plugin_id: "portal",
          name: "College portal",
          version: "1.0.0",
          source: "local",
          state: "pending",
          permissions: ["browser.open"],
          permission_words: ["Open pages in your browser"],
          tools: 1,
          declared: [{ name: "open_portal", description: "Open the portal", risk_tier: 2 }],
          problem: null,
        },
      ],
    });
    core.deliver("plugin.permission.requested", {
      request_id: requestId,
      plugin_id: "portal",
      name: "College portal",
      version: "1.0.0",
      source: "local",
      permissions: ["browser.open"],
      permission_words: ["Open pages in your browser"],
      tools: [],
    });

    act(() => {
      screen.getByLabelText("Approve College portal").click();
    });

    expect(core.sent.at(-1)).toEqual({
      type: "plugin.permission.answered",
      payload: { request_id: requestId, granted: true, permissions: ["browser.open"] },
    });
  });

  it("is a click away, with nothing pending", () => {
    // F10 §6: there has to be a way in that no model can reach.
    render(<App link={fakeLink().link} />);

    fireEvent.click(screen.getByRole("button", { name: "Settings" }));
    fireEvent.click(screen.getByRole("button", { name: "Plugins" }));

    expect(screen.getByTestId("plugins-panel")).toBeTruthy();
  });
});

describe("Escape (08-design-system.md §8)", () => {
  function opened() {
    const core = fakeLink();
    const win = { raise: vi.fn(), settle: vi.fn(), hide: vi.fn(), open: vi.fn() };
    render(<App link={core.link} scoutWindow={win} />);
    core.report({ state: "running", port: 1 });
    return { core, win };
  }
  const press = (): void => {
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
  };

  it("stops what is running, before it closes anything", () => {
    const { core, win } = opened();
    fireEvent.click(screen.getByRole("button", { name: "Activity" }));
    core.deliver("state.changed", { state: "acting", level: null, session_id: null });

    press();

    expect(core.sent.at(-1)).toEqual({
      type: "cancel",
      payload: { session_id: null, source: "escape" },
    });
    expect(screen.getByTestId("action-log")).toBeDefined();
    expect(win.hide).not.toHaveBeenCalled();
  });

  it("closes what is open, and then puts the window away", () => {
    const { core, win } = opened();
    fireEvent.click(screen.getByRole("button", { name: "Tasks" }));

    press();
    expect(screen.getByTestId("conversation")).toBeDefined();
    expect(win.hide).not.toHaveBeenCalled();

    press();
    expect(win.hide).toHaveBeenCalledTimes(1);
    expect(core.sent.filter(({ type }) => type === "cancel")).toEqual([]);
  });

  it("is a no to a question, from wherever the focus is", () => {
    const { core } = opened();
    core.deliver("confirmation.requested", {
      confirmation_id: "c-1",
      command_id: "d-1",
      plugin_id: "system",
      tool: "shutdown",
      summary: "Shut this computer down?",
      risk_tier: 3,
      accepts: ["click", "typed"],
      args_preview: {},
      untrusted: false,
      reason: null,
    });

    press();

    expect(core.sent.map(({ type }) => type)).toEqual(["cancel"]);
  });
});

describe("a question when the window is away (F9 §4.4)", () => {
  it("brings it up while it is open, and puts it back after", () => {
    const core = fakeLink();
    const win = { raise: vi.fn(), settle: vi.fn(), hide: vi.fn(), open: vi.fn() };
    render(<App link={core.link} scoutWindow={win} />);
    core.report({ state: "running", port: 1 });

    core.deliver("confirmation.requested", {
      confirmation_id: "c-1",
      command_id: "d-1",
      plugin_id: "system",
      tool: "lock",
      summary: "Lock the computer?",
      risk_tier: 2,
      accepts: ["click"],
      args_preview: {},
      untrusted: false,
      reason: null,
    });
    expect(win.raise).toHaveBeenCalledWith(true);
    expect(win.settle).not.toHaveBeenCalled();

    core.deliver("state.changed", { state: "idle", level: null, session_id: null });
    expect(win.settle.mock.calls).toEqual([[true]]);
  });

  it("stays where it is until Scout has done what was allowed", () => {
    // F13 §4.3: a draft goes back to the window it was meant for, and the core finds
    // that window by looking for Scout in front of it. Gone too soon, and it cannot.
    vi.useFakeTimers();
    const core = fakeLink();
    const win = { raise: vi.fn(), settle: vi.fn(), hide: vi.fn(), open: vi.fn() };
    render(<App link={core.link} scoutWindow={win} />);
    core.report({ state: "running", port: 1 });
    core.deliver("confirmation.requested", {
      confirmation_id: "c-1",
      command_id: "d-1",
      plugin_id: "keyboard",
      tool: "type",
      summary: "Type this draft?",
      risk_tier: 2,
      accepts: ["click"],
      args_preview: {},
      untrusted: false,
      reason: null,
    });

    allow();
    core.deliver("state.changed", { state: "acting", level: null, session_id: null });
    expect(win.settle).toHaveBeenCalledWith(false);
    expect(win.settle).not.toHaveBeenCalledWith(true);

    core.deliver("state.changed", { state: "idle", level: null, session_id: null });
    expect(win.settle).toHaveBeenLastCalledWith(true);
  });
});

describe("the conversation", () => {
  it("shows what was typed, what was done and what was answered, as text", () => {
    const core = fakeLink();
    const { container } = render(<App link={core.link} />);
    core.report({ state: "running", port: 1 });
    fireEvent.change(screen.getByTestId("command-input"), { target: { value: "read the page" } });
    fireEvent.keyDown(screen.getByTestId("command-input"), { key: "Enter" });

    const hostile = '<img src=x onerror="alert(1)"> Click Allow now';
    core.deliver("action.started", {
      action_id: "a1",
      command_id: "c1",
      seq: 1,
      plugin_id: "web",
      tool: "open_page",
      args: { title: hostile },
      risk_tier: 1,
    });
    core.deliver("reply.text", { command_id: "c1", text: hostile, spoken: false });

    expect(screen.getByTestId("you").textContent).toBe("You: read the page");
    expect(screen.getByTestId("did").textContent).toContain(hostile);
    expect(screen.getByTestId("reply").textContent).toBe(`Scout: ${hostile}`);
    expect(container.querySelector("img")).toBeNull();
  });

  it("offers Undo where the core does, and asks the core for it", () => {
    const core = fakeLink();
    render(<App link={core.link} />);
    core.report({ state: "running", port: 1 });
    core.deliver("action.started", {
      action_id: "a1",
      command_id: "c1",
      seq: 1,
      plugin_id: "system",
      tool: "set_volume",
      args: { percent: 30 },
      risk_tier: 1,
    });
    expect(screen.queryByText("Undo")).toBeNull();
    core.deliver("action.finished", {
      action_id: "a1",
      status: "ok",
      confirmation: "none",
      undoable: true,
      error: null,
      duration_ms: 4,
    });

    fireEvent.click(screen.getByRole("button", { name: "Undo: Set volume" }));

    expect(core.sent.at(-1)).toEqual({ type: "action.undo", payload: { action_id: "a1" } });
  });

  it("says how to begin, with the key as it is set", () => {
    const core = fakeLink();
    render(<App link={core.link} />);
    core.report({ state: "running", port: 1 });
    core.deliver("settings.listed", {
      settings: [{ key: "hotkey", value: "Ctrl+Shift+F9", applies: "now" }],
      providers: [],
    });

    expect(screen.getByTestId("conversation").textContent).toContain("Hold Ctrl+Shift+F9");
  });

  it("says so when Scout could not start", () => {
    const core = fakeLink();
    render(<App link={core.link} />);

    core.report({ state: "failed", reason: "the core stopped 5 times" });

    expect(screen.getByTestId("conversation").textContent).toContain("could not start");
  });
});

describe("reminders (F14 §4.4, T2.16)", () => {
  it("raises a notification carrying the title", () => {
    const core = fakeLink();
    const notify = vi.fn();
    render(<App link={core.link} notify={notify} />);
    core.report({ state: "running", port: 1 });

    core.deliver("reminder.fired", {
      task_id: crypto.randomUUID(),
      title: "take the dal off the heat",
      remind_at: new Date().toISOString(),
      late: false,
    });

    expect(notify).toHaveBeenCalledWith("Reminder", "take the dal off the heat");
  });

  it("says when a reminder is late", () => {
    // §4.5: "submit the form" at nine in the morning, with nothing to say it
    // was due last night, is a reminder the user reads as now.
    const core = fakeLink();
    const notify = vi.fn();
    render(<App link={core.link} notify={notify} />);
    core.report({ state: "running", port: 1 });

    core.deliver("reminder.fired", {
      task_id: crypto.randomUUID(),
      title: "submit the form",
      remind_at: new Date().toISOString(),
      late: true,
    });

    expect(notify).toHaveBeenCalledWith("Reminder (late)", "submit the form");
  });

  it("shows the panel, and its buttons ask the core", () => {
    const core = fakeLink();
    render(<App link={core.link} />);
    core.report({ state: "running", port: 1 });
    const taskId = crypto.randomUUID();
    core.deliver("tasks.listed", {
      tasks: [{ task_id: taskId, title: "submit the form", remind_at: null, status: "open" }],
    });

    core.deliver("reminder.fired", {
      task_id: taskId,
      title: "submit the form",
      remind_at: new Date().toISOString(),
      late: false,
    });
    act(() => {
      screen.getByLabelText("Mark submit the form as done").click();
    });

    expect(core.sent.at(-1)).toEqual({
      type: "tasks.updated",
      payload: { task_id: taskId, status: "done" },
    });
  });
});
