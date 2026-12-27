import { beforeEach, describe, expect, it, vi } from "vitest";

import { OrbFollower } from "./orb";

const show = vi.fn();
const place = vi.fn();
let follower: OrbFollower;
beforeEach(() => {
  show.mockClear();
  place.mockClear();
  follower = new OrbFollower({ show, place });
});

const listed = (value: unknown): { type: string; payload: Record<string, unknown> } => ({
  type: "settings.listed",
  payload: { settings: [{ key: "orb_position", value }] },
});

describe("what the orb is told", () => {
  it("AC1: gets the state and the level as they arrive", () => {
    follower.onFrame({ type: "state.changed", payload: { state: "listening", level: 0.4 } });
    follower.onFrame({ type: "state.changed", payload: { state: "acting", level: null } });
    follower.onFrame({ type: "reply.text", payload: { text: "Done." } });
    expect(show.mock.calls).toEqual([
      ["listening", 0.4],
      ["acting", null],
    ]);
  });

  it("keeps what it shows when it is sent a state it does not know", () => {
    follower.onFrame({ type: "state.changed", payload: { state: "dancing" } });
    expect(show).not.toHaveBeenCalled();
  });

  it("AC8: shows a core that is gone as gone", () => {
    follower.onConnection(true);
    follower.onConnection(false);
    expect(show.mock.calls).toEqual([
      ["idle", null],
      ["disconnected", null],
    ]);
  });
});

describe("AC4: where it is", () => {
  it("goes back to where it was left, once", () => {
    follower.onFrame(listed([1200, -40]));
    follower.onFrame(listed([5, 5]));
    expect(place.mock.calls).toEqual([[[1200, -40]]]);
  });

  it("has its usual corner until it is moved, or when the place cannot be read", () => {
    for (const value of [null, "here", [1], [1.5, 2]]) {
      place.mockClear();
      new OrbFollower({ show, place }).onFrame(listed(value));
      expect(place.mock.calls).toEqual([[null]]);
    }
  });

  it("appears even when the core never starts", () => {
    follower.onConnection(false);
    expect(place).toHaveBeenCalledWith(null);
  });
});
