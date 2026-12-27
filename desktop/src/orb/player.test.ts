import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Drawn } from "./motion";
import { OrbPlayer } from "./player";

let pending: ((at: number) => void) | null = null;
let at = 0;
const paint = vi.fn<(orb: Drawn) => void>();

/** Lets frames pass, and says how many the orb asked for. */
function frames(count: number): number {
  let drawn = 0;
  for (let index = 0; index < count && pending !== null; index += 1) {
    const draw = pending;
    pending = null;
    at += 1000 / 60;
    draw(at);
    drawn += 1;
  }
  return drawn;
}

let player: OrbPlayer;
beforeEach(() => {
  pending = null;
  at = 0;
  paint.mockClear();
  player = new OrbPlayer(paint, {
    frame: (draw) => {
      pending = draw;
      return 1;
    },
    cancel: () => {
      pending = null;
    },
  });
});

describe("the orb's frames", () => {
  it("draws every frame while it breathes or turns", () => {
    player.show("idle", null);
    expect(frames(300)).toBe(300);
    player.show("thinking", null);
    expect(frames(300)).toBe(300);
  });

  it("stops drawing once a still state has arrived, and starts again for the next", () => {
    player.show("confirming", null);
    expect(frames(300)).toBeLessThan(120);
    expect(paint.mock.lastCall?.[0].amber).toBeCloseTo(1, 2);
    player.show("listening", 0.5);
    expect(frames(60)).toBe(60);
  });

  it("asks for one frame at a time, however often the level arrives", () => {
    const asked = vi.fn(() => 1);
    const busy = new OrbPlayer(paint, { frame: asked, cancel: vi.fn() });
    for (let index = 0; index < 20; index += 1) busy.show("listening", index / 20);
    expect(asked).toHaveBeenCalledTimes(1);
  });

  it("draws once for each change with animations off", () => {
    player.setStill(true);
    paint.mockClear();
    player.show("listening", 0.9);
    player.show("speaking", 0.9);
    expect(paint).toHaveBeenCalledTimes(2);
    expect(paint.mock.lastCall?.[0]).toMatchObject({ level: 0, turned: 0, breath: 0 });
    expect(frames(10)).toBe(0);
  });

  it("does nothing while nobody can see it", () => {
    player.show("idle", null);
    frames(5);
    player.sleep();
    expect(frames(5)).toBe(0);
  });
});
