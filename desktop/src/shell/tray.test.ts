import { expect, it, vi } from "vitest";

import { TrayFollower } from "./tray";

it("says what the core says, and nothing before that", () => {
  const tell = vi.fn();
  const tray = new TrayFollower(tell);
  tray.onFrame({ type: "reply.text", payload: { text: "Muted." } });
  expect(tell).not.toHaveBeenCalled();

  tray.onFrame({
    type: "settings.listed",
    payload: { settings: [{ key: "wake_word", value: "bundled" }] },
  });
  tray.onFrame({ type: "settings.changed", payload: { key: "mic.muted", value: true } });
  tray.onFrame({ type: "settings.changed", payload: { key: "wake_word", value: "off" } });

  expect(tell.mock.calls).toEqual([
    [false, true],
    [true, true],
    [true, false],
  ]);
});
