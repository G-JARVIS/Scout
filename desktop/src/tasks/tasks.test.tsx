// Tests for the task panel and what the shell does with a reminder (T2.16).
//
// `F14-tasks-and-reminders.md` §4.4, §4.6 and §5. Two claims matter here and
// neither is about pixels: the panel's buttons say what the core is being
// asked to do, and a reminder is shown to the user even when Windows will not
// show a notification.

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { TaskRow } from "../ipc/generated";
import { INITIAL, reduce } from "../shell/session";
import { TaskPanel } from "./TaskPanel";
import { said } from "./when";

function task(overrides: Partial<TaskRow> = {}): TaskRow {
  return {
    task_id: crypto.randomUUID(),
    title: "submit the form",
    remind_at: null,
    status: "open",
    ...overrides,
  };
}

describe("the task panel", () => {
  it("names every open task", () => {
    render(
      <TaskPanel
        tasks={[task(), task({ title: "call the bank" })]}
        onUpdate={vi.fn()}
        onClose={vi.fn()}
      />,
    );

    expect(screen.getByText("submit the form")).toBeTruthy();
    expect(screen.getByText("call the bank")).toBeTruthy();
  });

  it("says so when there is nothing open", () => {
    render(<TaskPanel tasks={[]} onUpdate={vi.fn()} onClose={vi.fn()} />);

    expect(screen.getByTestId("no-tasks").textContent).toBe("Nothing is open.");
  });

  it("asks the core to complete, and does not complete anything itself", () => {
    const onUpdate = vi.fn();
    const row = task();
    render(<TaskPanel tasks={[row]} onUpdate={onUpdate} onClose={vi.fn()} />);

    fireEvent.click(screen.getByLabelText("Mark submit the form as done"));

    expect(onUpdate).toHaveBeenCalledWith(row.task_id, "done");
  });

  it("keeps cancelling apart from completing", () => {
    const onUpdate = vi.fn();
    const row = task();
    render(<TaskPanel tasks={[row]} onUpdate={onUpdate} onClose={vi.fn()} />);

    fireEvent.click(screen.getByLabelText("Cancel submit the form"));

    expect(onUpdate).toHaveBeenCalledWith(row.task_id, "cancelled");
  });

  it("shows a reminder's time where there is one", () => {
    const at = new Date();
    at.setHours(18, 0, 0, 0);
    render(
      <TaskPanel tasks={[task({ remind_at: at.toISOString() })]} onUpdate={vi.fn()} onClose={vi.fn()} />,
    );

    expect(screen.getByText(said(at.toISOString()))).toBeTruthy();
  });

  it("shows no time for a task that has no reminder", () => {
    expect(said(null)).toBe("");
    expect(said("not a date")).toBe("");
  });
});

describe("what the shell does with the core's tasks", () => {
  it("keeps the list the core sent", () => {
    const rows = [task()];

    const state = reduce(INITIAL, {
      kind: "frame",
      frame: { type: "tasks.listed", payload: { tasks: rows } } as never,
    });

    expect(state.tasks).toEqual(rows);
  });

  it("opens the panel when a reminder fires", () => {
    // F14 §4.4 opens the panel by clicking the notification; Windows gives the
    // plugin no click to listen for, so the reminder opens it (F14 §12).
    const state = reduce(INITIAL, {
      kind: "frame",
      frame: {
        type: "reminder.fired",
        payload: { task_id: crypto.randomUUID(), title: "submit the form", late: false },
      } as never,
    });

    expect(state.open).toBe("tasks");
  });

  it("closes again when the user asks", () => {
    const open = reduce(INITIAL, { kind: "go", to: "tasks" });

    expect(reduce(open, { kind: "go", to: "talk" }).open).toBe("talk");
  });
});
