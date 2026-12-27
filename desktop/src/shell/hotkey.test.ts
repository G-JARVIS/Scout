import { describe, expect, it, vi } from "vitest";

import { Hotkey } from "./hotkey";

const listed = (value: unknown): { type: string; payload: Record<string, unknown> } => ({
  type: "settings.listed",
  payload: { settings: [{ key: "theme", value: "dark" }, { key: "hotkey", value }], providers: [] },
});

describe("the push-to-talk key", () => {
  it("is the one the core has stored", async () => {
    const take = vi.fn().mockResolvedValue(undefined);
    const hotkey = new Hotkey(take, vi.fn());
    hotkey.onFrame(listed("ctrl+shift+k"));
    hotkey.onFrame({ type: "settings.changed", payload: { key: "hotkey", value: "f9" } });
    hotkey.onFrame({ type: "settings.changed", payload: { key: "theme", value: "light" } });
    await Promise.resolve();
    expect(take.mock.calls).toEqual([["ctrl+shift+k"], ["f9"]]);
    expect(hotkey.problem).toBeNull();
  });

  it("is not written down when another app holds it", async () => {
    const save = vi.fn();
    const hotkey = new Hotkey(vi.fn().mockRejectedValue("Another app is using that hotkey."), save);
    await expect(hotkey.change("alt+space")).rejects.toBe("Another app is using that hotkey.");
    expect(save).not.toHaveBeenCalled();
  });

  it("goes back to the stored one when the core refuses the change", async () => {
    const take = vi.fn().mockResolvedValue(undefined);
    const save = vi.fn();
    const hotkey = new Hotkey(take, save);
    hotkey.onFrame(listed("ctrl+alt+space"));
    await hotkey.change("ctrl+c");
    expect(save).toHaveBeenCalledWith("ctrl+c");
    hotkey.onFrame({ type: "error", payload: { code: "setting_refused" } });
    expect(take).toHaveBeenLastCalledWith("ctrl+alt+space");
  });

  it("says why the stored one could not be taken", async () => {
    const hotkey = new Hotkey(vi.fn().mockRejectedValue("Another app is using it."), vi.fn());
    hotkey.onFrame(listed("alt+space"));
    await vi.waitFor(() => {
      expect(hotkey.problem).toBe("Another app is using it.");
    });
  });

  it("ignores a list it cannot read", () => {
    const take = vi.fn();
    const hotkey = new Hotkey(take, vi.fn());
    hotkey.onFrame(listed(7));
    hotkey.onFrame({ type: "settings.listed", payload: { settings: "none" } });
    hotkey.onFrame({ type: "error", payload: { code: "setting_refused" } });
    expect(take).not.toHaveBeenCalled();
  });
});
