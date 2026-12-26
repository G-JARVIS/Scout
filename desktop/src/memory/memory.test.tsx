// Tests for the memory panel, the proposal card and the state behind them (T2.20).
//
// `F15-memory.md` §4.2, §4.5, §5 and §7. What matters here is not the layout:
// it is that a click says exactly what the core is being asked to do, that a
// delete is asked about first, and that a line Scout offers to remember is
// shown in the user's own words and saved only on a yes.

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { MemoryProposedPayload, MemoryRow } from "../ipc/generated";
import { INITIAL, reduce } from "../shell/session";
import { MemoryPanel } from "./MemoryPanel";
import { MemoryProposal } from "./MemoryProposal";
import { age } from "./age";

function memory(overrides: Partial<MemoryRow> = {}): MemoryRow {
  return {
    memory_id: "11111111-1111-4111-8111-111111111111",
    content: "my sister lives in Pune",
    kind: "fact",
    importance: 3,
    pinned: false,
    created_at: new Date().toISOString(),
    ...overrides,
  };
}

function frame(type: string, payload: Record<string, unknown>) {
  return {
    protocol: "1.0",
    id: "22222222-2222-4222-8222-222222222222",
    ts: new Date().toISOString(),
    corr_id: null,
    type,
    payload,
  };
}

function panel(overrides: Partial<Parameters<typeof MemoryPanel>[0]> = {}) {
  const handlers = {
    onEdit: vi.fn(),
    onPin: vi.fn(),
    onForget: vi.fn(),
    onForgetRecent: vi.fn(),
    onClose: vi.fn(),
  };
  render(<MemoryPanel memories={[memory()]} {...handlers} {...overrides} />);
  return handlers;
}

describe("the memory panel", () => {
  it("shows what is remembered, with its kind and age", () => {
    panel();

    expect(screen.getByText("my sister lives in Pune")).toBeTruthy();
    expect(screen.getByText(/fact/)).toBeTruthy();
  });

  it("says so when there is nothing yet", () => {
    panel({ memories: [] });

    expect(screen.getByTestId("no-memories").textContent).toBe("Nothing is remembered yet.");
  });

  it("edits a line to what the user typed", () => {
    const handlers = panel();

    fireEvent.click(screen.getByLabelText("Edit my sister lives in Pune"));
    fireEvent.change(screen.getByLabelText("Edit my sister lives in Pune"), {
      target: { value: "my sister lives in Nashik" },
    });
    fireEvent.click(screen.getByLabelText("Save my sister lives in Pune"));

    expect(handlers.onEdit).toHaveBeenCalledWith(
      "11111111-1111-4111-8111-111111111111",
      "my sister lives in Nashik",
    );
  });

  it("treats an emptied box as a cancel", () => {
    // An empty memory is not a memory, and blanking the box is far more likely
    // to be a change of mind than a request to store nothing.
    const handlers = panel();

    fireEvent.click(screen.getByLabelText("Edit my sister lives in Pune"));
    fireEvent.change(screen.getByLabelText("Edit my sister lives in Pune"), {
      target: { value: "   " },
    });
    fireEvent.click(screen.getByLabelText("Save my sister lives in Pune"));

    expect(handlers.onEdit).not.toHaveBeenCalled();
  });

  it("pins and unpins", () => {
    const handlers = panel();

    fireEvent.click(screen.getByLabelText("Pin my sister lives in Pune"));

    expect(handlers.onPin).toHaveBeenCalledWith("11111111-1111-4111-8111-111111111111", true);
  });

  it("offers to unpin one that is pinned", () => {
    const handlers = panel({ memories: [memory({ pinned: true })] });

    fireEvent.click(screen.getByLabelText("Unpin my sister lives in Pune"));

    expect(handlers.onPin).toHaveBeenCalledWith("11111111-1111-4111-8111-111111111111", false);
  });

  it("asks before forgetting one", () => {
    // The panel is the only place a memory can be read at all: a row deleted
    // by a mis-click is gone with nothing left to say what it said.
    const handlers = panel();

    fireEvent.click(screen.getByLabelText("Forget my sister lives in Pune"));

    expect(handlers.onForget).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Yes, forget my sister lives in Pune")).toBeTruthy();
  });

  it("forgets one once the question is answered", () => {
    const handlers = panel();

    fireEvent.click(screen.getByLabelText("Forget my sister lives in Pune"));
    fireEvent.click(screen.getByLabelText("Yes, forget my sister lives in Pune"));

    expect(handlers.onForget).toHaveBeenCalledWith("11111111-1111-4111-8111-111111111111");
  });

  it("keeps it when the user backs out", () => {
    const handlers = panel();

    fireEvent.click(screen.getByLabelText("Forget my sister lives in Pune"));
    fireEvent.click(screen.getByLabelText("Keep my sister lives in Pune"));

    expect(handlers.onForget).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Forget my sister lives in Pune")).toBeTruthy();
  });

  it("asks before forgetting the last hour, and says how long that is", () => {
    const handlers = panel();

    fireEvent.click(screen.getByLabelText("Forget the last hour"));

    expect(screen.getByTestId("forget-recent-question").textContent).toContain(
      "last 60 minutes",
    );
    expect(handlers.onForgetRecent).not.toHaveBeenCalled();
  });

  it("forgets the last hour with the window the core uses", () => {
    const handlers = panel();

    fireEvent.click(screen.getByLabelText("Forget the last hour"));
    fireEvent.click(screen.getByLabelText("Yes, forget the last hour"));

    expect(handlers.onForgetRecent).toHaveBeenCalledWith(60);
  });

  it("closes", () => {
    const handlers = panel();

    fireEvent.click(screen.getByLabelText("Close memory"));

    expect(handlers.onClose).toHaveBeenCalled();
  });
});

describe("the proposal card", () => {
  const proposal: MemoryProposedPayload = {
    proposal_id: "33333333-3333-4333-8333-333333333333",
    content: "they have an exam on friday",
    kind: "fact",
    source: null,
  };

  it("says where a line came from when Scout read it", () => {
    render(<MemoryProposal proposal={{ ...proposal, source: "clipboard" }} onAnswer={vi.fn()} />);

    expect(screen.getByTestId("proposal-source").textContent).toContain("clipboard");
  });

  it("says nothing about a source when there is none", () => {
    render(<MemoryProposal proposal={proposal} onAnswer={vi.fn()} />);

    expect(screen.queryByTestId("proposal-source")).toBeNull();
  });

  it("shows the line in the words it would save", () => {
    render(<MemoryProposal proposal={proposal} onAnswer={vi.fn()} />);

    expect(screen.getByTestId("proposal-content").textContent).toBe(
      "they have an exam on friday",
    );
  });

  it("answers yes with the proposal it was asked about", () => {
    const onAnswer = vi.fn();
    render(<MemoryProposal proposal={proposal} onAnswer={onAnswer} />);

    fireEvent.click(screen.getByLabelText("Remember it"));

    expect(onAnswer).toHaveBeenCalledWith("33333333-3333-4333-8333-333333333333", true);
  });

  it("answers no, which saves nothing", () => {
    const onAnswer = vi.fn();
    render(<MemoryProposal proposal={proposal} onAnswer={onAnswer} />);

    fireEvent.click(screen.getByLabelText("Do not remember it"));

    expect(onAnswer).toHaveBeenCalledWith("33333333-3333-4333-8333-333333333333", false);
  });
});

describe("the state behind them", () => {
  it("takes the set from memories.listed", () => {
    const next = reduce(INITIAL, {
      kind: "frame",
      frame: frame("memories.listed", { memories: [memory()] }),
    });

    expect(next.memories).toHaveLength(1);
  });

  it("opens the card when a proposal arrives", () => {
    const next = reduce(INITIAL, {
      kind: "frame",
      frame: frame("memory.proposed", {
        proposal_id: "33333333-3333-4333-8333-333333333333",
        content: "they have an exam on friday",
        kind: "fact",
      }),
    });

    expect(next.proposal?.content).toBe("they have an exam on friday");
  });

  it("clears the card once it is answered", () => {
    const withCard = reduce(INITIAL, {
      kind: "frame",
      frame: frame("memory.proposed", {
        proposal_id: "33333333-3333-4333-8333-333333333333",
        content: "they have an exam on friday",
        kind: "fact",
      }),
    });

    expect(reduce(withCard, { kind: "memory.answered" }).proposal).toBeNull();
  });

  it("opens and closes the panel", () => {
    const open = reduce(INITIAL, { kind: "memory.open" });

    expect(open.memoryOpen).toBe(true);
    expect(reduce(open, { kind: "memory.close" }).memoryOpen).toBe(false);
  });
});

describe("how old a memory is", () => {
  const now = Date.parse("2026-12-26T12:00:00Z");

  it.each([
    ["2026-12-26T11:59:30Z", "just now"],
    ["2026-12-26T11:30:00Z", "30 min ago"],
    ["2026-12-26T11:00:00Z", "an hour ago"],
    ["2026-12-26T08:00:00Z", "4 hours ago"],
    ["2026-12-25T12:00:00Z", "yesterday"],
    ["2026-12-20T12:00:00Z", "6 days ago"],
  ])("reads %s as %s", (iso, said) => {
    expect(age(iso, now)).toBe(said);
  });

  it("says nothing about a date it cannot read", () => {
    expect(age("not a date", now)).toBe("");
  });
});
