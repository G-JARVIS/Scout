// Tests for the command box (T1.9), against F3's acceptance criteria.

import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import { CommandBox } from "./CommandBox";
import { MAX_LENGTH, checkSubmission } from "./submit";

afterEach(() => {
  cleanup();
});

function open(props: Partial<Parameters<typeof CommandBox>[0]> = {}) {
  const onSubmit = vi.fn();
  const onClose = vi.fn();
  const { container } = render(<CommandBox onSubmit={onSubmit} onClose={onClose} {...props} />);
  return { onSubmit, onClose, container, input: screen.getByTestId("command-input") };
}

function type(input: HTMLElement, text: string): void {
  fireEvent.change(input, { target: { value: text } });
}

describe("AC1: opening", () => {
  it("opens focused", () => {
    // A box that opens unfocused makes the user click a window they just
    // summoned with the keyboard.
    const { input } = open();

    expect(document.activeElement).toBe(input);
  });

  it("starts empty", () => {
    const { input } = open();

    expect((input as HTMLInputElement).value).toBe("");
  });
});

describe("AC2: Enter submits", () => {
  it("sends the text once and clears", () => {
    const { onSubmit, input } = open();
    type(input, "open chrome");

    fireEvent.keyDown(input, { key: "Enter" });

    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(onSubmit).toHaveBeenCalledWith("open chrome", null);
    expect((input as HTMLInputElement).value).toBe("");
  });

  it("cannot be submitted twice by pressing Enter again", () => {
    // Clearing on submit rather than waiting for the core is what prevents a
    // slow route from being sent twice.
    const { onSubmit, input } = open();
    type(input, "shut down the computer");

    fireEvent.keyDown(input, { key: "Enter" });
    fireEvent.keyDown(input, { key: "Enter" });

    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it("carries the session it continues", () => {
    const { onSubmit, input } = open({ sessionId: "session-7" });
    type(input, "and the volume");

    fireEvent.keyDown(input, { key: "Enter" });

    expect(onSubmit).toHaveBeenCalledWith("and the volume", "session-7");
  });
});

describe("AC3: Escape closes", () => {
  it("closes and sends nothing", () => {
    const { onSubmit, onClose, input } = open();
    type(input, "delete everything");

    fireEvent.keyDown(input, { key: "Escape" });

    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onSubmit).not.toHaveBeenCalled();
  });
});

describe("AC4: an empty box", () => {
  it("sends nothing on Enter", () => {
    const { onSubmit, input } = open();

    fireEvent.keyDown(input, { key: "Enter" });

    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("treats spaces as empty", () => {
    const { onSubmit, input } = open();
    type(input, "    ");

    fireEvent.keyDown(input, { key: "Enter" });

    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("says nothing about it", () => {
    // The user knows the box is empty; an error for it is noise.
    const { input } = open();

    fireEvent.keyDown(input, { key: "Enter" });

    expect(screen.queryByTestId("problem")).toBeNull();
  });
});

describe("AC5: too long", () => {
  it("refuses and shows the count", () => {
    const { onSubmit, input } = open();
    type(input, "a".repeat(MAX_LENGTH + 1));

    fireEvent.keyDown(input, { key: "Enter" });

    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.getByTestId("problem").textContent).toContain(String(MAX_LENGTH + 1));
  });

  it("holds the over-long text rather than truncating it", () => {
    // Truncating a paste silently changes the command instead of refusing it,
    // and the box has to hold it to say how much too long it is.
    const { input } = open();
    const long = "a".repeat(MAX_LENGTH + 500);

    type(input, long);

    expect((input as HTMLInputElement).value).toHaveLength(long.length);
  });

  it("accepts exactly the limit", () => {
    const { onSubmit, input } = open();
    type(input, "a".repeat(MAX_LENGTH));

    fireEvent.keyDown(input, { key: "Enter" });

    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it("clears the problem once the text changes", () => {
    const { input } = open();
    type(input, "a".repeat(MAX_LENGTH + 1));
    fireEvent.keyDown(input, { key: "Enter" });

    type(input, "open chrome");

    expect(screen.queryByTestId("problem")).toBeNull();
  });
});

describe("while Scout is asking, or is not there", () => {
  it("says why, and keeps what was typed", () => {
    const { onSubmit, input } = open({ waiting: "Answer the question first." });
    type(input, "open chrome");

    fireEvent.keyDown(input, { key: "Enter" });

    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.getByTestId("problem").textContent).toBe("Answer the question first.");
    expect((input as HTMLInputElement).value).toBe("open chrome");
  });

  it("does not take the focus from a question, and has it back after", () => {
    const props = { onSubmit: vi.fn(), onClose: vi.fn() };
    const { rerender } = render(<CommandBox {...props} waiting="Answer the question first." />);
    expect(document.activeElement).toBe(document.body);

    rerender(<CommandBox {...props} />);

    expect(document.activeElement).toBe(screen.getByTestId("command-input"));
  });
});

describe("the submission rule on its own", () => {
  it("trims before measuring, so padding is not a command", () => {
    expect(checkSubmission("   open chrome   ", null)).toEqual({
      ok: true,
      payload: { text: "open chrome", session_id: null },
    });
  });

  it("passes a null session through as a real value", () => {
    // F3 §4.2: null means "start a new session", which is not the same as a
    // missing field.
    const checked = checkSubmission("hello", null);

    expect(checked.ok ? "session_id" in checked.payload : false).toBe(true);
  });

  it("refuses an over-long passage with its length", () => {
    const checked = checkSubmission("a".repeat(5000), null);

    expect(checked.ok).toBe(false);
    expect(checked.ok ? 0 : checked.count).toBe(5000);
  });
});

describe("the box inside the shell", () => {
  it("opens on the Ctrl+Space event and submits through the link", () => {
    // The wiring, not the component: the key reaches the box, the box reaches
    // the core, and nothing in between invents a route.
    const sent: { type: string; payload: unknown }[] = [];
    let openBox = (): void => {
      throw new Error("App never subscribed to the command box event");
    };

    render(
      <App
        link={{
          send: (type, payload) => {
      sent.push({ type, payload });
      return undefined;
    },
          onFrame: () => () => undefined,
          onStatus: (handler) => {
            handler({ state: "running", port: 51515 });
            return () => undefined;
          },
        }}
        onCommandBox={(open) => {
          openBox = open;
          return () => undefined;
        }}
      />,
    );

    act(() => {
      openBox();
    });
    fireEvent.change(screen.getByTestId("command-input"), { target: { value: "open chrome" } });
    fireEvent.keyDown(screen.getByTestId("command-input"), { key: "Enter" });

    expect(sent).toEqual([
      { type: "command.submit", payload: { text: "open chrome", session_id: null } },
    ]);
  });

  it("is not a confirmation: typing while the Guard waits sends nothing", () => {
    // F3 §6. "They typed it, so they meant it" is exactly the reasoning that
    // makes a pasted instruction dangerous.
    const sent: { type: string }[] = [];
    let openBox = (): void => undefined;
    let deliver: (frame: unknown) => void = () => undefined;

    render(
      <App
        link={{
          send: (type) => {
        sent.push({ type });
        return undefined;
      },
          onFrame: (handler) => {
            deliver = handler as (frame: unknown) => void;
            return () => undefined;
          },
          onStatus: (handler) => {
            handler({ state: "running", port: 51515 });
            return () => undefined;
          },
        }}
        onCommandBox={(open) => {
          openBox = open;
          return () => undefined;
        }}
      />,
    );

    act(() => {
      openBox();
      deliver({
        v: 1,
        id: "01",
        ts: "2026-12-24T09:00:00Z",
        type: "confirmation.requested",
        corr_id: null,
        payload: {
          confirmation_id: "c1",
          command_id: "x1",
          tool: "shell.run",
          args_preview: "format C:",
          risk_tier: 3,
          accepts: ["typed"],
          untrusted: false,
          reason: null,
        },
      });
    });

    fireEvent.change(screen.getByTestId("command-input"), { target: { value: "yes do it" } });
    fireEvent.keyDown(screen.getByTestId("command-input"), { key: "Enter" });

    expect(sent.filter((frame) => frame.type === "command.submit")).toEqual([]);
  });

  it("AC8: a question Scout asks back is shown above the box", () => {
    let deliver: (frame: unknown) => void = () => undefined;

    render(
      <App
        link={{
          send: () => undefined,
          onFrame: (handler) => {
            deliver = handler as (frame: unknown) => void;
            return () => undefined;
          },
          onStatus: (handler) => {
            handler({ state: "running", port: 51515 });
            return () => undefined;
          },
        }}
      />,
    );

    act(() => {
      deliver({
        v: 1,
        id: "02",
        ts: "2026-12-24T09:00:01Z",
        type: "clarification.requested",
        corr_id: null,
        payload: { command_id: "x1", question: "Which window?" },
      });
    });

    expect(screen.getByTestId("reply").textContent).toContain("Which window?");
    expect(document.activeElement).toBe(screen.getByTestId("command-input"));
  });
});
