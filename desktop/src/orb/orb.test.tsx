// Tests for the orb (T1.26), against F9's acceptance criteria.

import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Orb } from "./Orb";
import { ORB_VIEWS, appearanceFor, diameterFor, levelFor, worthRedrawing } from "./state";

describe("AC2: every state looks different", () => {
  it("gives each of the eight states its own colour and label", () => {
    const colours = new Set(ORB_VIEWS.map((view) => appearanceFor(view).colour));
    const labels = new Set(ORB_VIEWS.map((view) => appearanceFor(view).label));

    expect(colours.size).toBe(ORB_VIEWS.length);
    expect(labels.size).toBe(ORB_VIEWS.length);
  });

  it("names the state on the element, not only in its colour", () => {
    render(<Orb view="thinking" />);

    expect(screen.getByRole("button")).toHaveProperty("dataset.state", "thinking");
  });

  it("says what it is doing out loud", () => {
    // The orb is the whole interface most of the time; a screen reader user
    // gets the same information as everyone else.
    render(<Orb view="confirming" />);

    expect(screen.getByLabelText("Scout is waiting for your answer")).toBeDefined();
  });
});

describe("AC1: listening animates with the microphone level", () => {
  it("grows with the level", () => {
    expect(diameterFor(levelFor("listening", 0))).toBeLessThan(
      diameterFor(levelFor("listening", 1)),
    );
  });

  it("ignores a level outside the range the protocol allows", () => {
    expect(levelFor("listening", 5)).toBe(1);
    expect(levelFor("listening", -3)).toBe(0);
    expect(levelFor("listening", Number.NaN)).toBe(0);
  });

  it("ignores a level in any other state", () => {
    // A level left over from the last capture would make a thinking orb pulse
    // as though it were still hearing something.
    expect(levelFor("thinking", 0.9)).toBe(0);
    expect(levelFor("idle", 0.9)).toBe(0);
  });

  it("animates only while something is happening", () => {
    expect(appearanceFor("acting").animated).toBe(true);
    expect(appearanceFor("idle").animated).toBe(false);
    expect(appearanceFor("confirming").animated).toBe(false);
  });
});

describe("AC3: idle is click-through", () => {
  it("passes clicks through when idle and takes them otherwise", () => {
    // F9 §4.2. The window property is set by the shell; this is the part a
    // component can express.
    expect(appearanceFor("idle").clickThrough).toBe(true);
    expect(appearanceFor("listening").clickThrough).toBe(false);
  });

  it("does not pass clicks through when the core is gone", () => {
    // The one state the user may actually need to click.
    expect(appearanceFor("disconnected").clickThrough).toBe(false);
  });
});

describe("AC8: a dead core does not look like a resting one", () => {
  it("has a state of its own", () => {
    expect(appearanceFor("disconnected").colour).not.toBe(appearanceFor("idle").colour);
    expect(appearanceFor("disconnected").label).toContain("not running");
  });
});

describe("redrawing", () => {
  it("redraws on a state change", () => {
    expect(
      worthRedrawing({ view: "idle", level: 0 }, { view: "listening", level: 0 }),
    ).toBe(true);
  });

  it("does not redraw for a level nobody can see move", () => {
    // `state.changed` arrives with every level sample, and F9 §10 gives the
    // orb 50 ms to react.
    expect(
      worthRedrawing({ view: "listening", level: 0.5 }, { view: "listening", level: 0.505 }),
    ).toBe(false);
  });

  it("redraws for a level that moved", () => {
    expect(
      worthRedrawing({ view: "listening", level: 0.5 }, { view: "listening", level: 0.7 }),
    ).toBe(true);
  });
});

describe("clicking", () => {
  it("tells the shell, and does nothing itself", () => {
    const onClick = vi.fn();
    render(<Orb view="idle" onClick={onClick} />);

    screen.getByRole("button").click();

    expect(onClick).toHaveBeenCalledTimes(1);
  });
});
