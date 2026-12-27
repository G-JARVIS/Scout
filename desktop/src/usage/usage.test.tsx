// Tests for the usage panel (F23 §8, T3.17).

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import App from "../App";
import type { UnknownFrame } from "../ipc";
import type { CoreLink } from "../shell/link";
import { UsagePanel } from "./UsagePanel";
import { readUsage, summarise } from "./usage";

function days(counts: [commands: number, ok: number][]): Record<string, unknown>[] {
  return counts.map(([commands, ok], index) => ({
    kind: "day",
    day: `2026-12-${String(28 - counts.length + index).padStart(2, "0")}`,
    commands,
    ok,
    avg_total_ms: null,
    tokens: index === counts.length - 1 ? 1200 : 0,
  }));
}

const BUDGET = { kind: "budget", tokens: 5000 };
const RULE = { kind: "route", days: 7, route: "rule", median_ms: 1180, commands: 9 };

function frame(type: string, payload: Record<string, unknown>): UnknownFrame {
  return {
    protocol: "1.0",
    id: "44444444-4444-4444-8444-444444444444",
    ts: "2026-12-27T09:15:00Z",
    corr_id: null,
    type,
    payload,
  };
}

function show(rows: Record<string, unknown>[]): void {
  render(<UsagePanel usage={readUsage(rows)} onClose={() => undefined} />);
}

describe("the numbers", () => {
  it("AC1: ten commands of which eight were ok is ten and 80%", () => {
    show([...days([[0, 0], [10, 8]]), BUDGET]);
    fireEvent.click(screen.getByRole("button", { name: "Today" }));

    expect(screen.getByText("Commands").nextSibling?.textContent).toBe("10");
    expect(screen.getByText("Finished without a problem").nextSibling?.textContent).toBe("80%");
  });

  it("does not round one failure in a thousand up to none", () => {
    expect(summarise(readUsage(days([[1000, 999]])), 1).okPercent).toBe(99);
  });

  it("shows a week a day at a time, with the time of each route", () => {
    show([...days([[1, 1], [2, 2], [0, 0], [4, 4], [0, 0], [3, 3], [4, 2]]), RULE, BUDGET]);

    expect(screen.getByText("Commands a day").nextSibling?.textContent).toBe("2.0");
    expect(screen.getByText("Commands Scout knows").parentElement?.textContent).toContain("1.2 s");
    expect(screen.getByText(/middle of 9 commands/)).toBeTruthy();
  });

  it("AC5: claims no time for days whose commands are gone", () => {
    show([...days([[3, 3]]), RULE, BUDGET]);
    fireEvent.click(screen.getByRole("button", { name: "30 days" }));
    expect(screen.getByTestId("no-times")).toBeTruthy();
  });

  it("AC6: shows today's tokens against the limit", () => {
    show([...days([[3, 3]]), BUDGET]);
    const meter = screen.getByLabelText(/Tokens today: 1,?200 of 5,?000/);
    expect([meter.getAttribute("value"), meter.getAttribute("max")]).toEqual(["1200", "5000"]);
  });

  it("AC7: says so when there is nothing, and draws no chart", () => {
    const { container } = render(
      <UsagePanel usage={readUsage([...days([[0, 0]]), BUDGET])} onClose={() => undefined} />,
    );
    expect(screen.getByTestId("no-usage")).toBeTruthy();
    expect(container.querySelector("svg")).toBeNull();
  });

  it("can be read as text wherever it is a chart", () => {
    show([...days([[1, 1], [7, 5]]), BUDGET]);
    const rows = within(screen.getByRole("table", { hidden: true })).getAllByRole("row", {
      hidden: true,
    });
    expect(rows).toHaveLength(3);
    expect(rows[2]?.textContent).toContain("75");
  });

  it("leaves out a row it cannot read", () => {
    const usage = readUsage([{ kind: "day", day: "2026-12-27", commands: "ten" }, { kind: "new" }]);
    expect(usage).toEqual({ days: [], routes: [], budget: null });
  });
});

describe("the panel and the core", () => {
  it("AC4: asks when it opens, and again when a command is counted", () => {
    let hear: (frame: UnknownFrame) => void = () => undefined;
    let open: () => void = () => undefined;
    const send = vi.fn();
    const link: CoreLink = {
      send,
      onFrame: (handler) => {
        hear = handler;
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
        onUsageRequested={(handler) => {
          open = handler;
          return () => undefined;
        }}
      />,
    );
    const asked = (): number => send.mock.calls.filter(([type]) => type === "query").length;

    act(() => {
      hear(frame("metrics.updated", {}));
    });
    expect(asked()).toBe(0);

    act(() => {
      open();
    });
    expect(asked()).toBe(1);
    act(() => {
      hear(frame("query.result", { resource: "metrics", rows: days([[1, 1]]), next_cursor: null }));
    });
    expect(screen.getByText("Commands a day").nextSibling?.textContent).toBe("1.0");

    act(() => {
      hear(frame("metrics.updated", {}));
    });
    expect(asked()).toBe(2);
  });
});
