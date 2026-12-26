// Tests for the action log panel and the state behind it (T3.2, T3.3).
//
// `F17-action-log-and-undo.md` §8. The core decides what a row says and what may
// be undone; what matters here is that the panel shows exactly that, asks for
// the right thing, and never offers more than it was told.

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import App from "../App";
import type { UnknownFrame } from "../ipc";
import type { CoreLink } from "../shell/link";
import { INITIAL, reduce, type SessionState } from "../shell/session";
import { ActionLogPanel } from "./ActionLogPanel";
import { NO_FILTER, parseRow, type LogRow } from "./log";

const FIRST = "11111111-1111-4111-8111-111111111111";
const SECOND = "22222222-2222-4222-8222-222222222222";
const COMMAND = "33333333-3333-4333-8333-333333333333";

function wire(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    action_id: FIRST,
    command_id: COMMAND,
    created_at: "2026-12-26T09:14:00+00:00",
    plugin_id: "system",
    tool: "set_volume",
    args: { percent: 30 },
    risk_tier: 1,
    confirmation: "none",
    status: "ok",
    error: null,
    undoable: true,
    undoes: null,
    ...overrides,
  };
}

function row(overrides: Record<string, unknown> = {}): LogRow {
  const parsed = parseRow(wire(overrides));
  if (parsed === null) throw new Error("the test's own row does not parse");
  return parsed;
}

function frame(type: string, payload: Record<string, unknown>): UnknownFrame {
  return {
    protocol: "1.0",
    id: "44444444-4444-4444-8444-444444444444",
    ts: "2026-12-26T09:15:00Z",
    corr_id: null,
    type,
    payload,
  };
}

function started(actionId: string): UnknownFrame {
  return frame("action.started", {
    action_id: actionId,
    command_id: COMMAND,
    seq: 1,
    plugin_id: "system",
    tool: "set_volume",
    args: { percent: 30 },
    risk_tier: 1,
  });
}

function finished(actionId: string, overrides: Record<string, unknown> = {}): UnknownFrame {
  return frame("action.finished", {
    action_id: actionId,
    status: "ok",
    confirmation: "none",
    undoable: true,
    error: null,
    duration_ms: 12,
    ...overrides,
  });
}

function page(rows: Record<string, unknown>[], next: string | null = null): UnknownFrame {
  return frame("query.result", { resource: "actions", rows, next_cursor: next });
}

function after(state: SessionState, ...frames: UnknownFrame[]): SessionState {
  return frames.reduce((now, each) => reduce(now, { kind: "frame", frame: each }), state);
}

const ASKED = reduce(INITIAL, { kind: "log.asked", page: "first" });

function panel(overrides: Partial<Parameters<typeof ActionLogPanel>[0]> = {}) {
  const handlers = {
    onFilter: vi.fn(),
    onMore: vi.fn(),
    onUndo: vi.fn(),
    onVerify: vi.fn(),
    onClose: vi.fn(),
  };
  render(
    <ActionLogPanel
      rows={[row()]}
      filter={NO_FILTER}
      plugins={[]}
      loading={false}
      more={false}
      note=""
      check={null}
      {...handlers}
      {...overrides}
    />,
  );
  return handlers;
}

describe("AC1: pages", () => {
  it("adds an older page after the first and keeps the order", () => {
    const first = after(ASKED, page([wire()], "7"));
    const both = after(
      reduce(first, { kind: "log.asked", page: "more" }),
      page([wire({ action_id: SECOND })]),
    );

    expect(first.logCursor).toBe("7");
    expect(both.logRows.map((each) => each.actionId)).toEqual([FIRST, SECOND]);
    expect(both.logCursor).toBeNull();
  });

  it("asks for older rows only when there are some", () => {
    const handlers = panel({ more: true });

    fireEvent.click(screen.getByText("Show older"));

    expect(handlers.onMore).toHaveBeenCalledOnce();
  });

  it("drops the answer to a filter the user has since changed", () => {
    const asked = reduce(ASKED, { kind: "log.asked", page: "first" });
    const late = after(asked, page([wire()]));

    expect(late.logRows).toEqual([]);
    expect(after(late, page([wire({ action_id: SECOND })])).logRows).toHaveLength(1);
  });
});

describe("AC2 and AC3: a row", () => {
  it("shows its plugin, tool, arguments, tier, confirmation and result", () => {
    panel({
      rows: [
        row({
          tool: "shutdown",
          risk_tier: 3,
          confirmation: "typed",
          status: "failed",
          error: "no_device",
          undoable: false,
        }),
      ],
    });

    const text = screen.getByTestId("action").textContent;
    for (const part of ["system.shutdown", "percent: 30", "T3", "typed yes", "failed", "no device"])
      expect(text).toContain(part);
    expect(screen.getByRole("time").getAttribute("datetime")).toBe("2026-12-26T09:14:00+00:00");
  });

  it("shows a masked value as it came and arguments as text", () => {
    panel({ rows: [row({ args: { text: "***", title: "<b>hello</b>" } })] });

    expect(screen.getByTestId("action").textContent).toContain("text: ***");
    expect(screen.getByTestId("action").querySelector("b")).toBeNull();
  });

  it("leaves out a row it cannot read", () => {
    const state = after(ASKED, page([wire({ status: "exploded" }), wire({ action_id: SECOND })]));

    expect(state.logRows.map((each) => each.actionId)).toEqual([SECOND]);
  });
});

describe("AC4: what is running", () => {
  it("appears when it starts and settles when it ends", () => {
    const running = after(INITIAL, started(FIRST));
    const settled = after(running, finished(FIRST));

    expect(running.logRows[0]).toMatchObject({ status: "running", undoable: false });
    expect(settled.logRows).toHaveLength(1);
    expect(settled.logRows[0]).toMatchObject({ status: "ok", undoable: true });
  });

  it("is still there when a page arrives without it, and once when it arrives with it", () => {
    const running = after(ASKED, started(SECOND));

    expect(after(running, page([wire()])).logRows.map((each) => each.actionId)).toEqual([
      SECOND,
      FIRST,
    ]);
    expect(after(running, page([wire({ action_id: SECOND })])).logRows).toHaveLength(1);
  });

  it("does not stay running when the core goes away", () => {
    const gone = reduce(after(INITIAL, started(FIRST)), { kind: "disconnected" });

    expect(gone.logRows).toEqual([]);
  });

  it("does not appear in a list that is filtered", () => {
    const filtered = reduce(INITIAL, {
      kind: "log.filter",
      filter: { ...NO_FILTER, status: "failed" },
    });

    expect(after(filtered, started(FIRST)).logRows).toEqual([]);
  });
});

describe("AC5 and AC6: undo", () => {
  it("asks to undo the row that was clicked", () => {
    const handlers = panel({ rows: [row({ action_id: SECOND, undoable: false }), row()] });

    fireEvent.click(screen.getByRole("button", { name: /^Undo system\.set_volume/ }));

    expect(handlers.onUndo).toHaveBeenCalledWith(FIRST);
  });

  it("offers nothing the core did not offer", () => {
    panel({ rows: [row({ undoable: false })] });

    expect(screen.queryByRole("button", { name: /^Undo/ })).toBeNull();
  });

  it("marks the first row undone and stops offering it", () => {
    const state = after(
      ASKED,
      page([wire()]),
      finished(FIRST, { status: "undone", undoable: false }),
    );

    expect(state.logRows[0]).toMatchObject({ status: "undone", undoable: false });
  });

  it("says why an undo was not done", () => {
    const state = after(INITIAL, frame("error", { code: "not_undoable", message: "It is gone." }));
    panel({ note: state.logNote });

    expect(screen.getByTestId("log-note").textContent).toBe("It is gone.");
  });
});

describe("AC8: verify", () => {
  it("asks, and says how many rows add up", () => {
    const handlers = panel({ check: { checked: 12, ok: true, problems: [] } });

    fireEvent.click(screen.getByText("Verify"));

    expect(handlers.onVerify).toHaveBeenCalledOnce();
    expect(screen.getByTestId("log-check").textContent).toBe("All 12 actions in the log add up.");
  });

  it("names the first row that does not add up", () => {
    panel({
      check: {
        checked: 12,
        ok: false,
        problems: [
          { action_id: FIRST, problem: "this row was changed after it was written" },
          { action_id: SECOND, problem: "the row before this one was changed or is missing" },
        ],
      },
    });

    const text = screen.getByTestId("log-check").textContent;
    expect(text).toContain("altered");
    expect(text).toContain("system.set_volume");
    expect(text).toContain("this row was changed after it was written");
  });

  it("says so when the problem is with the whole log", () => {
    panel({
      check: { checked: 2, ok: false, problems: [{ action_id: null, problem: "its end is gone" }] },
    });

    expect(screen.getByTestId("log-check").textContent).toContain(
      "The log as a whole: its end is gone",
    );
  });
});

describe("the panel in the app", () => {
  function app() {
    const send = vi.fn();
    let deliver: (each: UnknownFrame) => void = () => undefined;
    let open: () => void = () => undefined;
    const link: CoreLink = {
      send,
      onFrame: (handler) => {
        deliver = handler;
        return () => undefined;
      },
      onStatus: (handler) => {
        handler({ state: "running" } as Parameters<typeof handler>[0]);
        return () => undefined;
      },
    };
    render(
      <App
        link={link}
        onLogRequested={(handler) => {
          open = handler;
          return () => undefined;
        }}
      />,
    );
    act(() => {
      open();
    });
    return {
      send,
      deliver: (each: UnknownFrame) => {
        act(() => {
          deliver(each);
        });
      },
    };
  }

  it("asks for the newest fifty when the tray opens it, and shows them", () => {
    const { send, deliver } = app();

    expect(send).toHaveBeenCalledWith("query", {
      resource: "actions",
      filter: {},
      limit: 50,
      cursor: null,
    });
    deliver(page([wire()]));
    expect(within(screen.getByTestId("action-log")).getAllByTestId("action")).toHaveLength(1);
  });

  it("asks the core again when the filter changes", () => {
    const { send } = app();

    fireEvent.change(screen.getByLabelText("Show results"), { target: { value: "refused" } });

    expect(send).toHaveBeenLastCalledWith("query", {
      resource: "actions",
      filter: { status: "refused" },
      limit: 50,
      cursor: null,
    });
  });

  it("sends the undo and the check", () => {
    const { send, deliver } = app();
    deliver(page([wire()]));

    fireEvent.click(screen.getByRole("button", { name: /^Undo/ }));
    expect(send).toHaveBeenLastCalledWith("action.undo", { action_id: FIRST });

    fireEvent.click(screen.getByText("Verify"));
    expect(send).toHaveBeenLastCalledWith("actions.verify", {});
  });
});
