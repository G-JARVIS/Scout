// The start-up banner (F16, T2.21).
//
// What matters here is not the pixels: it is that the lines the core composed
// are the lines shown, and that the banner is easy to get rid of -- a click, a
// key, or typing a command (AC5).

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { BriefingBanner } from "./BriefingBanner";
import { INITIAL, reduce } from "../shell/session";
import type { UnknownFrame } from "../ipc";

const LINES = [
  { kind: "greeting" as const, text: "Hello, Gandharva." },
  { kind: "tasks" as const, text: "2 open tasks: fees and laundry." },
];

function briefingFrame(): UnknownFrame {
  return {
    v: 1,
    id: "11111111-1111-4111-8111-111111111111",
    ts: "2026-03-14T12:30:00Z",
    type: "briefing.ready",
    payload: { lines: LINES, spoken: true },
  } as unknown as UnknownFrame;
}

describe("BriefingBanner", () => {
  it("shows every line the core sent, in order", () => {
    render(<BriefingBanner lines={LINES} onDismiss={vi.fn()} />);

    const shown = screen.getAllByRole("listitem").map((item) => item.textContent);
    expect(shown).toEqual(["Hello, Gandharva.", "2 open tasks: fees and laundry."]);
  });

  it("shows nothing at all when there is nothing to show", () => {
    render(<BriefingBanner lines={[]} onDismiss={vi.fn()} />);

    expect(screen.queryByTestId("briefing")).toBeNull();
  });

  it("dismisses on the button", () => {
    const dismiss = vi.fn();
    render(<BriefingBanner lines={LINES} onDismiss={dismiss} />);

    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));

    expect(dismiss).toHaveBeenCalledOnce();
  });

  it("dismisses on any key, wherever the user is looking", () => {
    const dismiss = vi.fn();
    render(<BriefingBanner lines={LINES} onDismiss={dismiss} />);

    fireEvent.keyDown(window, { key: "a" });

    expect(dismiss).toHaveBeenCalledOnce();
  });

  it("is labelled, so a screen reader announces what it is", () => {
    render(<BriefingBanner lines={LINES} onDismiss={vi.fn()} />);

    expect(screen.getByLabelText("Startup briefing")).toBeTruthy();
  });
});

describe("the briefing in the session state", () => {
  it("keeps the lines the core sent", () => {
    const state = reduce(INITIAL, { kind: "frame", frame: briefingFrame() });

    expect(state.briefing).toEqual(LINES);
  });

  it("drops them when the user dismisses it", () => {
    const shown = reduce(INITIAL, { kind: "frame", frame: briefingFrame() });

    expect(reduce(shown, { kind: "briefing.dismissed" }).briefing).toEqual([]);
  });

  it("drops them when the user types a command instead", () => {
    const shown = reduce(INITIAL, { kind: "frame", frame: briefingFrame() });

    expect(reduce(shown, { kind: "box.submitted", id: "1", text: "open chrome" }).briefing).toEqual([]);
  });

  it("leaves the rest of the state alone", () => {
    const state = reduce(INITIAL, { kind: "frame", frame: briefingFrame() });

    expect(state.view).toBe(INITIAL.view);
    expect(state.confirmation).toBeNull();
  });
});
