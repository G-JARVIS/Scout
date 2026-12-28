// The settings screen (F18), against a core that is only a list of frames.

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import App, { type AppProps } from "../App";
import type { UnknownFrame } from "../ipc";
import type { CoreLink } from "../shell/link";
import { pressed } from "./hotkeys";

const VALUES: Record<string, unknown> = {
  "profile.display_name": "Asha",
  language: "auto",
  timezone: "Asia/Kolkata",
  hotkey: "ctrl+alt+space",
  theme: "dark",
  chime_on_done: true,
  stt_engine: "local",
  wake_word: "off",
  provider: "gemini",
  offline: false,
  daily_token_budget: 1_000_000,
  mask_sensitive: true,
  file_folders: null,
  "retention.conversations_days": 90,
  "retention.actions_days": 180,
  "retention.logs_days": 14,
};
const row = (kind: string, has_key: boolean) => ({
  kind,
  model: "m",
  address: null,
  has_key,
  needs_key: true,
  supported: true,
});

function open(section: string, props: Partial<AppProps> = {}) {
  const hearers = new Set<(frame: UnknownFrame) => void>();
  let status: Parameters<CoreLink["onStatus"]>[0] = () => undefined;
  const sent: { type: string; payload: unknown; id: string }[] = [];
  const link: CoreLink = {
    onFrame: (listener) => {
      hearers.add(listener);
      return () => hearers.delete(listener);
    },
    onStatus: (listener) => {
      status = listener;
      return () => undefined;
    },
    send: (type, payload) => {
      const id = `frame-${String(sent.length)}`;
      sent.push({ type, payload, id });
      return id;
    },
  };
  const arrives = (type: string, payload: object, corr: string | null = null): void => {
    const frame = { protocol: "1.0", id: "x", ts: "t", corr_id: corr, type, payload: { ...payload } };
    act(() => {
      for (const hear of [...hearers]) hear(frame);
    });
  };
  const list = (changed: Record<string, unknown> = {}): void => {
    arrives("settings.listed", {
      settings: Object.entries({ ...VALUES, ...changed }).map(([key, value]) => ({
        key,
        value,
        applies: key === "timezone" ? "next_start" : "now",
      })),
      providers: [row("gemini", true), row("groq", false)],
    });
  };
  const fail = (code: string, message: string): void => {
    arrives("error", { code, message, command_id: null }, sent.at(-1)?.id ?? null);
  };
  render(<App link={link} {...props} />);
  act(() => {
    status({ state: "running", port: 1 });
  });
  list();
  fireEvent.click(screen.getByRole("button", { name: "Settings" }));
  const nav = screen.getByRole("navigation", { name: "Settings" });
  fireEvent.click(within(nav).getByRole("button", { name: section }));
  return { sent, arrives, list, fail, last: () => sent.at(-1) };
}

const set = (key: string, value: unknown) => ({ type: "settings.set", payload: { key, value } });
const select = (label: string) => screen.getByLabelText<HTMLSelectElement>(label);
const shown = (label: string) => select(label).selectedOptions[0]?.text;
const choose = (label: string, option: string): void => {
  const found = [...select(label).options].find((each) => each.text === option);
  fireEvent.change(select(label), { target: { value: found?.value } });
};
const press = (name: string): void => {
  fireEvent.click(screen.getByRole("button", { name }));
};

describe("a setting", () => {
  it("AC1, AC4: is shown as it is, with the ones that wait for the next start", () => {
    open("General");
    expect(screen.getByLabelText<HTMLInputElement>("What Scout calls you").value).toBe("Asha");
    expect(screen.getByTestId("hotkey").textContent).toBe("Ctrl+Alt+Space");
    expect(screen.getAllByText(/next start/)).toHaveLength(1);
  });

  it("AC2: moves when the core has written it, and not when it is clicked", () => {
    const core = open("Voice");
    const chime = screen.getByRole("switch", { name: "When something is done" });
    fireEvent.click(chime);
    expect(core.last()).toMatchObject(set("chime_on_done", false));
    expect(chime.getAttribute("aria-checked")).toBe("true");
    core.list({ chime_on_done: false });
    expect(chime.getAttribute("aria-checked")).toBe("false");
  });

  it("AC3: goes back with the reason when the core refuses", () => {
    const core = open("Privacy");
    expect(shown("Technical logs")).toBe("14 days");
    choose("The log of what Scout did", "7 days");
    core.fail("setting_refused", "At least as long as that.");
    expect(shown("The log of what Scout did")).toBe("180 days");
    expect(screen.getByRole("alert").textContent).toBe("At least as long as that.");
  });

  it("AC3: does the same for what was typed", () => {
    const core = open("Model");
    const field = screen.getByLabelText<HTMLInputElement>("Tokens a day, at most");
    fireEvent.change(field, { target: { value: "5" } });
    fireEvent.keyDown(field, { key: "Enter" });
    fireEvent.blur(field);
    expect(core.sent).toHaveLength(1);
    expect(core.last()).toMatchObject(set("daily_token_budget", 5));
    core.fail("setting_refused", "Too few.");
    expect(field.value).toBe("1000000");
  });
});

describe("what is said before a change is made", () => {
  it("AC6: the recording leaves this laptop only after a yes", () => {
    const core = open("Voice");
    choose("Where speech becomes text", "At Groq");
    expect(core.sent).toEqual([]);
    expect(screen.getByText(/will leave this laptop/)).toBeDefined();
    press("Keep them here");
    expect(core.sent).toEqual([]);
    choose("Where speech becomes text", "At Groq");
    press("Send recordings to Groq");
    expect(core.last()).toMatchObject(set("stt_engine", "groq"));
  });

  it("numbers and passwords stay hidden until a yes, and Escape is a no", () => {
    const core = open("Privacy");
    fireEvent.click(screen.getByRole("switch", { name: "Hide numbers and passwords" }));
    fireEvent.keyDown(screen.getByText(/Aadhaar/), { key: "Escape" });
    expect(core.sent).toEqual([]);
    expect(screen.queryByText(/Aadhaar/)).toBeNull();
    expect(screen.getByTestId("settings")).toBeDefined();
  });
});

describe("AC5: a provider key", () => {
  it("goes to Windows and into no frame, and is gone from the screen after", async () => {
    const storeProviderKey = vi.fn().mockResolvedValue(undefined);
    const core = open("Model", { storeProviderKey });
    press("Set up Groq");
    const field = screen.getByLabelText<HTMLInputElement>("The key for Groq");
    fireEvent.change(field, { target: { value: "a-made-up-value" } });
    fireEvent.submit(field);
    await waitFor(() => {
      expect(field.value).toBe("");
    });
    expect(storeProviderKey).toHaveBeenCalledWith("groq", "a-made-up-value");
    expect(core.last()).toMatchObject({ type: "setup.refresh" });
    expect(JSON.stringify(core.sent)).not.toContain("a-made-up-value");
  });
});

describe("taking data out, and deleting it", () => {
  const word = "Type DELETE to go on";

  it("AC7: says where the export is, or why there is none", () => {
    const core = open("Privacy");
    press("Export everything");
    core.fail("internal", "The disk is full");
    expect(screen.getByRole("alert").textContent).toBe("The disk is full");
    press("Export everything");
    core.arrives("data.export.ready", { path: "C:\\scout.zip", bytes: 9 });
    expect(screen.getByTestId("export-path").textContent).toContain("C:\\scout.zip");
  });

  it.each(["", "delete", "DELETE "])("AC8: sends nothing when the word is %j", (typed) => {
    const core = open("Privacy");
    press("Delete everything");
    fireEvent.change(screen.getByLabelText(word), { target: { value: typed } });
    fireEvent.submit(screen.getByRole("form", { name: "Delete everything" }));
    expect(core.sent).toEqual([]);
  });

  it.each([true, false])("AC8: asks about the keys, answered %j", (keys) => {
    const core = open("Privacy");
    press("Delete everything");
    const box = screen.getByRole<HTMLInputElement>("checkbox");
    expect(box.checked).toBe(false);
    if (keys) fireEvent.click(box);
    fireEvent.change(screen.getByLabelText(word), { target: { value: "DELETE" } });
    fireEvent.submit(screen.getByRole("form", { name: "Delete everything" }));
    expect(core.last()).toMatchObject({
      type: "data.erase",
      payload: { scope: "all", confirm_text: "DELETE", keys },
    });
  });

  it("leaves nothing on the screen after everything is deleted", () => {
    const core = open("Privacy");
    core.arrives("reply.text", { command_id: "c", text: "Your exam is on Monday." });
    core.arrives("data.erased", { scope: "all", left: [] });
    press("Talk");
    expect(document.body.textContent).not.toContain("Your exam");
  });
});

describe("the push-to-talk key", () => {
  it("is asked of Windows first, and stays when another app has it", async () => {
    const change = vi.fn().mockRejectedValue("Another app is using that hotkey.");
    const core = open("General", { hotkey: { change, onProblem: () => () => undefined } });
    const button = screen.getByRole("button", { name: "Change the push-to-talk key" });
    fireEvent.click(button);
    fireEvent.keyDown(button, { code: "F9", key: "F9" });
    expect((await screen.findByRole("alert")).textContent).toContain("Another app");
    expect(core.sent).toEqual([]);
    expect(screen.getByTestId("hotkey").textContent).toBe("Ctrl+Alt+Space");
  });

  it("is read by the place of the key", () => {
    const held = { ctrlKey: true, altKey: false, shiftKey: true };
    expect(pressed({ ...held, code: "Digit5" })).toBe("ctrl+shift+5");
    expect(pressed({ ...held, code: "ShiftLeft" })).toBeNull();
  });
});

describe("Scout's browser window", () => {
  it("F20 AC10: signs out of all sites, and says when some of it stayed", () => {
    const core = open("Privacy");
    press("Sign out of all sites");
    expect(core.last()).toMatchObject({ type: "browser.sign_out", payload: {} });
    core.arrives("browser.signed_out", { removed: true });
    expect(screen.getByText("You are signed out of every site.")).toBeTruthy();
    press("Sign out of all sites");
    core.arrives("browser.signed_out", { removed: false });
    expect(screen.getByRole("alert").textContent).toContain("could not be removed");
  });
});
