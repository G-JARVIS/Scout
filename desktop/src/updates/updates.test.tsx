// Being told about a new version, and agreeing to it (07-quality.md §8, T3.18).

import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import { installUpdate, readStatus, type UpdateStatus, type Updates } from "./updates";

const NEW: UpdateStatus = { current: "0.3.0", version: "0.3.1", notes: "Better.", tooOld: false };
const NONE: UpdateStatus = { current: "0.3.0", version: null, notes: null, tooOld: false };

afterEach(cleanup);

async function app(first: UpdateStatus, install = vi.fn(() => Promise.resolve())) {
  let now = first;
  let tell: () => void = () => undefined;
  const updates: Updates = {
    status: () => Promise.resolve(now),
    onChange: (listener) => {
      tell = listener;
      return () => undefined;
    },
    install,
  };
  await act(async () => {
    render(<App updates={updates} />);
    await Promise.resolve();
  });
  return {
    install,
    becomes: async (next: UpdateStatus) => {
      now = next;
      await act(async () => {
        tell();
        await Promise.resolve();
      });
    },
  };
}

const card = (): HTMLElement | null => screen.queryByTestId("update");
const press = async (name: string): Promise<void> => {
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name }));
    await Promise.resolve();
  });
};

describe("the update notice", () => {
  it("says nothing when there is nothing newer", async () => {
    await app(NONE);
    expect(card()).toBeNull();
  });

  it("names the version, and installs nothing by itself", async () => {
    const { install, becomes } = await app(NONE);
    await becomes(NEW);

    expect(card()?.textContent).toContain("0.3.1");
    expect(card()?.textContent).toContain("Better.");
    expect(install).not.toHaveBeenCalled();
  });

  it("installs the version that was on the screen, after the click", async () => {
    const { install } = await app(NEW);
    await press("Install and restart");

    expect(install).toHaveBeenCalledExactlyOnceWith("0.3.1");
  });

  it("goes away after Later, until there is another version", async () => {
    const { install, becomes } = await app(NEW);
    await press("Later");
    expect(card()).toBeNull();

    await becomes(NEW);
    expect(card()).toBeNull();
    await becomes({ ...NEW, version: "0.3.2" });
    expect(card()?.textContent).toContain("0.3.2");
    expect(install).not.toHaveBeenCalled();
  });

  it("says why it could not be installed, and offers it again", async () => {
    const refused = vi.fn(() => Promise.reject(new Error("That update did not come from Scout.")));
    await app(NEW, refused);
    await press("Install and restart");

    expect(screen.getByRole("alert").textContent).toBe("That update did not come from Scout.");
    expect(screen.getByRole("button", { name: "Install and restart" })).toBeTruthy();
  });

  it("stays when the version is too old, with or without a newer one", async () => {
    const { becomes } = await app({ ...NEW, tooOld: true });
    expect(card()?.textContent).toContain("no longer supported");
    expect(screen.queryByRole("button", { name: "Later" })).toBeNull();

    await becomes({ ...NONE, tooOld: true });
    expect(card()?.textContent).toContain("no longer supported");
    expect(within(screen.getByTestId("update")).queryByRole("button")).toBeNull();
  });
});

describe("installing", () => {
  function parts(fails?: "download" | "install") {
    const done: string[] = [];
    const step = (name: string) => () => {
      done.push(name);
      return name === fails ? Promise.reject(new Error(name)) : Promise.resolve();
    };
    return {
      done,
      steps: { download: step("download"), install: step("install") },
      core: { stop: step("stop"), start: step("start") },
    };
  }

  it("checks the download before it stops anything", async () => {
    const { done, steps, core } = parts("download");
    await expect(installUpdate("0.3.1", steps, core)).rejects.toThrow("download");
    expect(done).toEqual(["download"]);
  });

  it("stops the core before the installer replaces it", async () => {
    const { done, steps, core } = parts();
    await installUpdate("0.3.1", steps, core);
    expect(done).toEqual(["download", "stop", "install"]);
  });

  it("starts the core again when the installer would not start", async () => {
    const { done, steps, core } = parts("install");
    await expect(installUpdate("0.3.1", steps, core)).rejects.toThrow("install");
    expect(done).toEqual(["download", "stop", "install", "start"]);
  });
});

describe("what the shell reports", () => {
  it("is read field by field", () => {
    expect(readStatus({ current: "0.3.0", version: "0.3.1", notes: null, too_old: true })).toEqual({
      current: "0.3.0",
      version: "0.3.1",
      notes: null,
      tooOld: true,
    });
  });

  it.each([null, "0.3.1", {}, { current: 1 }, { current: "0.3.0", version: 2 }])(
    "offers nothing when it makes no sense: %j",
    (reply) => {
      expect(readStatus(reply).version).toBeNull();
      expect(readStatus(reply).tooOld).toBe(false);
    },
  );
});
