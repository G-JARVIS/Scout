import { afterEach, describe, expect, it, vi } from "vitest";

import { applyTheme, isThemeChoice } from "./theme";

/** Windows' own setting, which jsdom does not have. */
function windowsPrefers(light: boolean): { change: (light: boolean) => void; listeners: number } {
  const listening = new Set<() => void>();
  const media = {
    matches: light,
    addEventListener: (_: string, call: () => void) => listening.add(call),
    removeEventListener: (_: string, call: () => void) => listening.delete(call),
  };
  vi.stubGlobal("matchMedia", () => media);
  return {
    change: (next) => {
      media.matches = next;
      for (const call of listening) call();
    },
    get listeners() {
      return listening.size;
    },
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the theme", () => {
  it("is the one the user chose, whatever Windows says", () => {
    const windows = windowsPrefers(true);
    const root = document.createElement("div");
    applyTheme("dark", root);
    windows.change(true);
    expect(root.dataset["theme"]).toBe("dark");
  });

  it("follows Windows when it is left to Windows, until told to stop", () => {
    const windows = windowsPrefers(false);
    const root = document.createElement("div");
    const stop = applyTheme("system", root);
    expect(root.dataset["theme"]).toBe("dark");

    windows.change(true);
    expect(root.dataset["theme"]).toBe("light");

    stop();
    expect(windows.listeners).toBe(0);
  });

  it("knows a theme from anything else a setting could hold", () => {
    expect(["system", "dark", "light"].every(isThemeChoice)).toBe(true);
    expect([null, "", "Dark", 1].some(isThemeChoice)).toBe(false);
  });
});
