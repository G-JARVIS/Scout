import { describe, expect, it } from "vitest";

import { TARGETS, resting, step, still, type Drawn } from "./motion";
import { ORB_VIEWS, type OrbView } from "./state";

function after(from: Drawn, view: OrbView, level: number, seconds: number): Drawn {
  let now = from;
  for (let at = 0; at < seconds; at += 1 / 60) now = step(now, view, level, 1 / 60);
  return now;
}

describe("AC2: each state looks like itself", () => {
  it("has targets of its own", () => {
    const looks = ORB_VIEWS.map((view) => {
      const { size, bright, hue, amber, grey, ring, follows } = TARGETS[view];
      return JSON.stringify({ size, bright, hue, amber, grey, ring, follows });
    });
    expect(new Set(looks).size).toBe(ORB_VIEWS.length);
  });

  it("is amber only for a question, and grey only without a core", () => {
    for (const view of ORB_VIEWS) {
      expect(TARGETS[view].amber).toBe(view === "confirming" ? 1 : 0);
      expect(TARGETS[view].grey).toBe(view === "disconnected" ? 1 : 0);
    }
  });

  it("holds still for a question and without a core", () => {
    for (const view of ["confirming", "disconnected"] as const) {
      const settled = after(resting(view), view, 1, 1);
      expect(step(settled, view, 1, 1 / 60)).toEqual(settled);
    }
  });
});

describe("AC1: it follows the voice", () => {
  it("follows while listening and speaking, and at no other time", () => {
    for (const view of ORB_VIEWS) {
      const level = after(resting(view), view, 0.8, 0.5).level;
      if (view === "listening" || view === "speaking") expect(level).toBeCloseTo(0.8, 1);
      else expect(level).toBe(0);
    }
  });

  it("rises faster than it falls", () => {
    const up = after(resting("listening"), "listening", 1, 0.1).level;
    const down = 1 - after({ ...resting("listening"), level: 1 }, "listening", 0, 0.1).level;
    expect(up).toBeGreaterThan(down);
  });

  it("does not believe a level outside the range", () => {
    expect(after(resting("listening"), "listening", 9, 1).level).toBeLessThanOrEqual(1);
    expect(after(resting("listening"), "listening", Number.NaN, 1).level).toBe(0);
  });
});

describe("motion", () => {
  it("has changed state within 250 ms, without passing it", () => {
    const now = after(resting("idle"), "confirming", 0, 0.25);
    expect(now.amber).toBeGreaterThan(0.94);
    expect(now.amber).toBeLessThanOrEqual(1);
  });

  it("does not jump after the computer slept", () => {
    const now = step(resting("thinking"), "thinking", 0, 3600);
    expect(now.turned).toBeLessThan(0.1);
  });

  it("breathes when idle, and finishes the breath when a command begins", () => {
    const halfway = after(resting("idle"), "idle", 0, 1);
    expect(halfway.breath).toBeGreaterThan(1);
    expect(step(halfway, "listening", 0, 1 / 60).breath).toBeGreaterThan(halfway.breath);
    expect(after(halfway, "listening", 0, 3).breath).toBe(0);
  });

  it("has nothing that moves for somebody who asked for less of it", () => {
    for (const view of ORB_VIEWS) {
      expect(still(view)).toMatchObject({ level: 0, turned: 0, breath: 0 });
      expect(still(view)).toEqual(still(view));
    }
  });
});
