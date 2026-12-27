// The card that offers one next step (F21, T3.13).

import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type { UnknownFrame } from "../ipc";
import type { CoreLink } from "../shell/link";
import { SECONDS } from "./SuggestionCard";

const ID = "55555555-5555-4555-8555-555555555555";
const OFFER = { suggestion_id: ID, command_id: ID, text: "See what is still on your list?" };

function app(): { sent: [string, unknown][]; arrives: (type: string, payload: object) => void } {
  let hear: (frame: UnknownFrame) => void = () => undefined;
  const sent: [string, unknown][] = [];
  const link: CoreLink = {
    onFrame: (listener) => {
      hear = listener;
      return () => undefined;
    },
    onStatus: () => () => undefined,
    send: (type, payload) => {
      sent.push([type, payload]);
      return undefined;
    },
  };
  render(<App link={link} />);
  return {
    sent,
    arrives: (type, payload) => {
      act(() => {
        hear({
          protocol: "1.0",
          id: ID,
          ts: "2026-12-27T09:15:00Z",
          corr_id: null,
          type,
          payload: { ...payload },
        });
      });
    },
  };
}

const card = (): HTMLElement | null => screen.queryByTestId("suggestion");

describe("the suggestion card", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it.each([
    ["Yes", true],
    ["No thanks", false],
  ])("AC4: %s is sent once and closes it", (name, accepted) => {
    const shell = app();
    shell.arrives("suggestion.offered", OFFER);
    fireEvent.click(screen.getByRole("button", { name }));

    expect(shell.sent).toEqual([["suggestion.answered", { suggestion_id: ID, accepted }]]);
    expect(card()).toBeNull();
  });

  it("AC3: goes by itself, and says nothing to the core", () => {
    const shell = app();
    shell.arrives("suggestion.offered", OFFER);
    act(() => {
      vi.advanceTimersByTime(SECONDS * 1000 - 1);
    });
    expect(card()).not.toBeNull();
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(card()).toBeNull();
    expect(shell.sent).toEqual([]);
  });

  it("goes when the user says something else", () => {
    const shell = app();
    shell.arrives("suggestion.offered", OFFER);
    shell.arrives("command.routed", {});
    expect(card()).toBeNull();
  });

  it("does not take the focus from what the user is doing", () => {
    const shell = app();
    const before = document.activeElement;
    shell.arrives("suggestion.offered", OFFER);
    expect(document.activeElement).toBe(before);
  });

  it("AC8: can be switched off from the card itself", () => {
    const shell = app();
    shell.arrives("suggestion.offered", OFFER);
    fireEvent.click(screen.getByRole("button", { name: "Stop suggesting" }));

    expect(shell.sent).toContainEqual(["settings.set", { key: "suggestions", value: false }]);
    expect(card()).toBeNull();
  });
});
