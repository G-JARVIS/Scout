// The mode editor (F11 §6, T3.33).

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ModesListedPayload } from "../ipc/generated";
import { Modes, type ModesProps } from "./Modes";

afterEach(cleanup);

const LISTED: ModesListedPayload = {
  modes: [
    {
      id: "m1",
      name: "study",
      phrases: ["study mode", "padhai mode"],
      steps: [{ kind: "timer", minutes: 50, label: "study timer", optional: false }],
      allow_only: true,
    },
  ],
  tools: [
    {
      plugin: "apps",
      tool: "open_app",
      description: "Open an app.",
      params: { name: { type: "string", required: true } },
    },
  ],
};

function open(given: Partial<ModesProps> = {}) {
  const props: ModesProps = {
    modes: LISTED,
    problem: undefined,
    onSaveMode: vi.fn(),
    onDeleteMode: vi.fn(),
    ...given,
  };
  const view = render(<Modes {...props} />);
  return { props, view };
}

const press = (name: string): void => {
  fireEvent.click(screen.getByRole("button", { name }));
};
const type = (label: string, value: string): void => {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
};

describe("the mode editor", () => {
  it("saves a new mode with its steps", () => {
    const { props } = open();
    press("New mode");
    type("Name", "writing");
    type("Say this to start it", "writing mode, likhna mode");
    press("Add a step");
    type("Step 1 name", "notepad");
    press("Save");

    expect(props.onSaveMode).toHaveBeenCalledWith({
      id: null,
      name: "writing",
      phrases: ["writing mode", " likhna mode"],
      steps: [{ kind: "tool", plugin: "apps", tool: "open_app", arguments: { name: "notepad" } }],
      allow_only: false,
    });
  });

  it("changes one without losing what it had", () => {
    const { props } = open();
    press("Change study");
    type("Step 1 minutes", "30");
    press("Save");

    expect(props.onSaveMode).toHaveBeenCalledWith(
      expect.objectContaining({
        id: "m1",
        allow_only: true,
        steps: [{ kind: "timer", minutes: 30, label: "study timer", optional: false }],
      }),
    );
  });

  it("keeps the form open with the reason when the core refuses", () => {
    const { props, view } = open();
    press("Change study");
    press("Save");
    view.rerender(<Modes {...props} problem="Step 2 (system.shutdown) asks before it runs." />);

    expect(screen.getByRole("alert").textContent).toContain("Step 2");
    expect(screen.getByRole("form", { name: "Mode" })).toBeDefined();
  });

  it("closes the form when the core lists the modes again", () => {
    const { props, view } = open();
    press("Change study");
    press("Save");
    view.rerender(<Modes {...props} modes={{ ...LISTED }} />);

    expect(screen.queryByRole("form", { name: "Mode" })).toBeNull();
  });

  it("deletes only on a second click", () => {
    const { props } = open();
    press("Delete study");
    expect(props.onDeleteMode).not.toHaveBeenCalled();
    press("Delete study for good");
    expect(props.onDeleteMode).toHaveBeenCalledWith("m1");
  });
});
