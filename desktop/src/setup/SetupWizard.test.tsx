// First-run setup, from the shell's side (07-quality.md §12, T2.41).
//
// A fake link, like the rest of the shell's tests: what matters here is what
// the wizard sends and when, and the one thing it must never send.

import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type { UnknownFrame } from "../ipc";
import type { SetupStatusPayload } from "../ipc/generated";
import type { CoreLink } from "../shell/link";
import type { Status } from "../core/supervisor";
import { SetupWizard } from "./SetupWizard";
import { ORDER, answerable, firstStep, next } from "./steps";

afterEach(cleanup);

const FRESH: SetupStatusPayload = {
  remaining: ["name", "provider", "models", "privacy", "demo"],
  display_name: "",
  provider: "gemini",
  has_key: false,
  offline: false,
  models_missing: ["whisper-base", "piper"],
  models_total: 10,
  completed_version: null,
};

function status(changes: Partial<SetupStatusPayload> = {}): SetupStatusPayload {
  return { ...FRESH, ...changes };
}

function fakeLink() {
  const frames: ((frame: UnknownFrame) => void)[] = [];
  const statuses: ((status: Status) => void)[] = [];
  const sent: { type: string; payload: unknown }[] = [];

  const link: CoreLink = {
    send: (type, payload) => {
      sent.push({ type, payload });
      return undefined;
    },
    onFrame: (handler) => {
      frames.push(handler);
      return () => frames.splice(frames.indexOf(handler), 1);
    },
    onStatus: (handler) => {
      statuses.push(handler);
      return () => statuses.splice(statuses.indexOf(handler), 1);
    },
  };

  return {
    link,
    sent,
    deliver(type: string, payload: Record<string, unknown>) {
      act(() => {
        for (const handler of frames) {
          handler({
            protocol: "1.0",
            id: crypto.randomUUID(),
            ts: new Date().toISOString(),
            corr_id: null,
            type,
            payload,
          });
        }
      });
    },
  };
}

function wizard(overrides: Partial<Parameters<typeof SetupWizard>[0]> = {}) {
  const props = {
    status: status(),
    downloading: null,
    problem: null,
    offlineProblem: "",
    onSetting: vi.fn(),
    onKey: vi.fn<(provider: string, key: string) => Promise<void>>(() => Promise.resolve()),
    onRefresh: vi.fn(),
    onModels: vi.fn(),
    onDemo: vi.fn(),
    onDone: vi.fn(),
    language: "auto",
    mic: null,
    onMicTest: vi.fn(),
    hotkey: "Ctrl+Alt+Space",
    hotkeyProblem: null,
    ...overrides,
  };
  const view = render(<SetupWizard {...props} />);
  return { ...props, view };
}

// --- The order of the steps -------------------------------------------------

describe("the seven steps of §12", () => {
  it("shows all of them, so the user knows how far there is to go", () => {
    wizard();

    for (const step of ORDER) {
      expect(screen.getByTestId(`step-${step}`)).toBeDefined();
    }
  });

  it("opens on the first thing the core says is missing", () => {
    expect(firstStep(status())).toBe("name");
    expect(firstStep(status({ remaining: ["provider", "models", "privacy", "demo"] }))).toBe(
      "provider",
    );
    expect(firstStep(status({ remaining: ["models", "privacy", "demo"] }))).toBe("models");
  });

  it("opens on the privacy screen when nothing is outstanding", () => {
    // The wizard is only shown at all while something remains, so this is the
    // case where the last two screens are what is left.
    expect(firstStep(status({ remaining: ["privacy", "demo"] }))).toBe("privacy");
    expect(firstStep(status({ remaining: [] }))).toBe("privacy");
  });

  it("walks §12's order, with the hotkey between the name and the model", () => {
    expect(next("name")).toBe("hotkey");
    expect(next("hotkey")).toBe("provider");
    expect(next("provider")).toBe("models");
    expect(next("models")).toBe("privacy");
    expect(next("privacy")).toBe("demo");
    expect(next("demo")).toBe("demo");
  });

  it("waits for the user on the screens the core cannot see", () => {
    // The hotkey screen is the case: nothing the core knows says whether the
    // user has held the key and seen the orb light up, so only their click
    // moves past it.
    expect(answerable("hotkey")).toBe(false);
    expect(answerable("privacy")).toBe(false);
    expect(answerable("demo")).toBe(false);
    expect(answerable("name")).toBe(true);
    expect(answerable("provider")).toBe(true);
    expect(answerable("models")).toBe(true);
  });

  it("moves on when the core says the step is done, not when the click happens", () => {
    const { view } = wizard();
    expect(screen.getByLabelText("What should Scout call you?")).toBeDefined();

    view.rerender(
      <SetupWizard
        status={status({ remaining: ["provider", "models", "privacy", "demo"] })}
        downloading={null}
        problem={null}
        offlineProblem=""
        onSetting={vi.fn()}
        onKey={vi.fn(() => Promise.resolve())}
        onRefresh={vi.fn()}
        onModels={vi.fn()}
        onDemo={vi.fn()}
        onDone={vi.fn()}
        language="auto"
        mic={null}
        onMicTest={vi.fn()}
        hotkey="Ctrl+Alt+Space"
        hotkeyProblem={null}
      />,
    );

    expect(screen.getByTestId("mic-hint")).toBeDefined();

    // And it stays there until the user says the hotkey works.
    fireEvent.click(screen.getByTestId("hotkey-works"));
    expect(screen.getByLabelText("Provider")).toBeDefined();
  });
});

// --- Steps 1 and 2: the name and the language -------------------------------

describe("step 1, who Scout is talking to", () => {
  it("sends the name to the core", () => {
    const { onSetting } = wizard();

    fireEvent.change(screen.getByLabelText("What should Scout call you?"), {
      target: { value: "Gandharva" },
    });
    fireEvent.click(screen.getByText("Continue"));

    expect(onSetting).toHaveBeenCalledWith("profile.display_name", "Gandharva");
  });

  it("refuses an empty name rather than sending one", () => {
    const { onSetting } = wizard();

    fireEvent.click(screen.getByText("Continue"));

    expect(onSetting).not.toHaveBeenCalled();
    expect(screen.getByTestId("setup-problem")).toBeDefined();
  });

  it("offers Hinglish, because that is what half the commands are", () => {
    const { onSetting } = wizard();

    fireEvent.change(screen.getByLabelText("The language you speak"), {
      target: { value: "hinglish" },
    });

    expect(onSetting).toHaveBeenCalledWith("language", "hinglish");
  });
});

// --- Step 4: the key, which does not go over IPC ----------------------------

describe("step 4, the provider key", () => {
  const atProvider = status({ remaining: ["provider", "models", "privacy", "demo"] });

  it("hands the key to the command, never to a frame", async () => {
    const { onKey, onSetting, onRefresh } = wizard({ status: atProvider });

    fireEvent.change(screen.getByLabelText("Key"), { target: { value: "AIza-not-real" } });
    fireEvent.click(screen.getByTestId("store-key"));

    await waitFor(() => {
      expect(onKey).toHaveBeenCalledWith("gemini", "AIza-not-real");
    });
    // The provider is a setting; the key is not. Only the first goes out as a
    // frame, and the core is asked to look for the second.
    expect(onSetting).toHaveBeenCalledWith("provider", "gemini");
    expect(onRefresh).toHaveBeenCalled();
  });

  it("clears the field once the key is stored", async () => {
    wizard({ status: atProvider });
    const field = screen.getByLabelText<HTMLInputElement>("Key");

    fireEvent.change(field, { target: { value: "AIza-not-real" } });
    fireEvent.click(screen.getByTestId("store-key"));

    await waitFor(() => {
      expect(field.value).toBe("");
    });
  });

  it("never shows the key as it is typed", () => {
    wizard({ status: atProvider });

    expect(screen.getByLabelText("Key")).toHaveProperty("type", "password");
  });

  it("says what went wrong and keeps the step open", async () => {
    const { onSetting } = wizard({
      status: atProvider,
      onKey: vi.fn(() => Promise.reject(new Error("the core could not store the key (exit 1)"))),
    });

    fireEvent.change(screen.getByLabelText("Key"), { target: { value: "AIza-not-real" } });
    fireEvent.click(screen.getByTestId("store-key"));

    await waitFor(() => {
      expect(screen.getByTestId("setup-problem").textContent).toContain("exit 1");
    });
    // Not recorded as the provider: a key that was not stored is not a setup
    // step that was finished.
    expect(onSetting).not.toHaveBeenCalled();
  });

  it("will not send an empty key", () => {
    wizard({ status: atProvider });

    expect(screen.getByTestId("store-key")).toHaveProperty("disabled", true);
  });

  it("offers the offline choice, which needs no key at all", () => {
    const { onSetting, onKey } = wizard({ status: atProvider });

    fireEvent.click(screen.getByTestId("offline"));

    expect(onSetting).toHaveBeenCalledWith("offline", true);
    expect(onKey).not.toHaveBeenCalled();
  });

  it("F22 AC5: says why it could not go offline, and stays on the step", () => {
    wizard({ status: atProvider, offlineProblem: "Ollama is not running on this laptop." });

    expect(screen.getByTestId("offline-problem").textContent).toContain("not running");
    expect(screen.getByTestId("store-key")).toBeTruthy();
  });

  it("says where the key is kept, because that is the question users ask", () => {
    wizard({ status: atProvider });

    expect(screen.getByText(/Windows Credential Manager/)).toBeDefined();
  });
});

// --- Step 5: the models -----------------------------------------------------

describe("step 5, the download", () => {
  const atModels = status({ remaining: ["models", "privacy", "demo"] });

  it("starts itself: there is nothing to decide", () => {
    const { onModels } = wizard({ status: atModels });

    expect(onModels).toHaveBeenCalledTimes(1);
  });

  it("asks once, not once per render", () => {
    const { onModels, view } = wizard({ status: atModels });

    view.rerender(
      <SetupWizard
        status={atModels}
        downloading={0.4}
        problem={null}
        offlineProblem=""
        onSetting={vi.fn()}
        onKey={vi.fn(() => Promise.resolve())}
        onRefresh={vi.fn()}
        onModels={onModels}
        onDemo={vi.fn()}
        onDone={vi.fn()}
        language="auto"
        mic={null}
        onMicTest={vi.fn()}
        hotkey="Ctrl+Alt+Space"
        hotkeyProblem={null}
      />,
    );

    expect(onModels).toHaveBeenCalledTimes(1);
  });

  it("shows how far it has got", () => {
    wizard({ status: atModels, downloading: 0.42 });

    expect(screen.getByTestId("download")).toHaveProperty("value", 0.42);
    expect(screen.getByTestId("models-left").textContent).toBe("8 of 10 installed");
  });

  it("offers a retry when the download failed", () => {
    const { onModels } = wizard({ status: atModels, problem: "the network went away" });

    expect(screen.getByTestId("download-problem").textContent).toContain("network");

    fireEvent.click(screen.getByTestId("retry-download"));

    expect(onModels).toHaveBeenCalledTimes(2);
  });
});

// --- Steps 6 and 7 ----------------------------------------------------------

describe("the last two screens", () => {
  it("says what leaves the laptop and what does not", () => {
    wizard({ status: status({ remaining: ["privacy", "demo"] }) });

    const privacy = screen.getByTestId("privacy");
    expect(privacy.textContent).toContain("encrypted file on this laptop");
    expect(privacy.textContent).toContain("never runs as administrator");
  });

  it("ends with a command the user runs themselves", () => {
    const { onDemo, onDone } = wizard({ status: status({ remaining: ["privacy", "demo"] }) });

    fireEvent.click(screen.getByTestId("understood"));
    fireEvent.click(screen.getByTestId("run-demo"));
    expect(onDemo).toHaveBeenCalledWith("what is on today");

    fireEvent.click(screen.getByTestId("finish"));
    expect(onDone).toHaveBeenCalled();
  });
});

// --- Through the root component, over real frames ---------------------------

describe("the wizard in the shell", () => {
  it("is not shown until the core says what setup needs", () => {
    const { link } = fakeLink();
    render(<App link={link} />);

    expect(screen.queryByTestId("setup")).toBeNull();
  });

  it("takes over the window when something is outstanding", () => {
    const fake = fakeLink();
    render(<App link={fake.link} />);

    fake.deliver("setup.status", { ...FRESH });

    expect(screen.getByTestId("setup")).toBeDefined();
  });

  it("goes away once the core says setup is finished", () => {
    const fake = fakeLink();
    render(<App link={fake.link} />);
    fake.deliver("setup.status", { ...FRESH });

    fake.deliver("setup.status", {
      ...FRESH,
      remaining: [],
      models_missing: [],
      completed_version: "0.1.0",
    });

    expect(screen.queryByTestId("setup")).toBeNull();
  });

  it("sends an answer as settings.set, and the key through the command", async () => {
    const fake = fakeLink();
    const store = vi.fn<(provider: string, key: string) => Promise<void>>(() => Promise.resolve());
    render(<App link={fake.link} storeProviderKey={store} />);
    fake.deliver("setup.status", { ...FRESH, remaining: ["provider", "models", "privacy", "demo"] });

    fireEvent.change(screen.getByLabelText("Key"), { target: { value: "AIza-not-real" } });
    fireEvent.click(screen.getByTestId("store-key"));

    await waitFor(() => {
      expect(store).toHaveBeenCalledWith("gemini", "AIza-not-real");
    });
    // The rule this whole arrangement exists for: no frame carries the key.
    expect(JSON.stringify(fake.sent)).not.toContain("AIza-not-real");
    expect(fake.sent.map((frame) => frame.type)).toContain("settings.set");
    expect(fake.sent.map((frame) => frame.type)).toContain("setup.refresh");
  });

  it("fills the bar from the progress frames", () => {
    const fake = fakeLink();
    render(<App link={fake.link} />);
    fake.deliver("setup.status", { ...FRESH, remaining: ["models", "privacy", "demo"] });

    fake.deliver("models.progress", {
      name: "whisper-base",
      done_bytes: 50,
      total_bytes: 100,
      index: 1,
      of: 2,
    });

    // Half of the first of two models is a quarter of the run.
    expect(screen.getByTestId("download")).toHaveProperty("value", 0.25);
  });

  it("shows what a failed download reported", () => {
    const fake = fakeLink();
    render(<App link={fake.link} />);
    fake.deliver("setup.status", { ...FRESH, remaining: ["models", "privacy", "demo"] });

    fake.deliver("models.ready", {
      installed: [],
      still_missing: ["whisper-base"],
      error: "the digest did not match",
    });

    expect(screen.getByTestId("download-problem").textContent).toContain("digest");
  });

  it("stands aside for a confirmation, which is about something waiting", () => {
    const fake = fakeLink();
    render(<App link={fake.link} />);
    fake.deliver("setup.status", { ...FRESH });

    fake.deliver("confirmation.requested", {
      confirmation_id: crypto.randomUUID(),
      tier: "T2",
      tool: "web.open_url",
      summary: "open example.com",
      args_preview: {},
      accepts: ["voice", "click"],
      is_untrusted: false,
      timeout_s: 30,
    });

    expect(screen.queryByTestId("setup")).toBeNull();
  });

  it("asks the core to finish when the user does", () => {
    const fake = fakeLink();
    render(<App link={fake.link} />);
    fake.deliver("setup.status", { ...FRESH, remaining: ["privacy", "demo"] });

    fireEvent.click(screen.getByTestId("understood"));
    fireEvent.click(screen.getByTestId("finish"));

    expect(fake.sent.map((frame) => frame.type)).toContain("setup.completed");
  });
});

// --- Step 2: the microphone (T3.31) ------------------------------------------

describe("the microphone test", () => {
  const atHotkey = status({ remaining: ["provider", "models", "privacy", "demo"] });
  const open = (given: Partial<Parameters<typeof SetupWizard>[0]> = {}) => {
    const onMicTest = vi.fn();
    const { view, ...props } = wizard({ onMicTest, ...given });
    view.rerender(<SetupWizard {...props} status={atHotkey} />);
    return { onMicTest };
  };
  const level = (): string | null =>
    screen.getByRole("meter", { name: "Microphone level" }).getAttribute("aria-valuenow");

  it("opens the microphone only when asked", () => {
    const { onMicTest } = open();
    expect(onMicTest).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Test the microphone" }));
    expect(onMicTest).toHaveBeenLastCalledWith(true);
  });

  it("shows how loud it is, and can be stopped", () => {
    const { onMicTest } = open({ mic: { level: 0.4, running: true, problem: null } });
    expect(level()).toBe("40");

    fireEvent.click(screen.getByRole("button", { name: "Stop the test" }));
    expect(onMicTest).toHaveBeenLastCalledWith(false);
  });

  it("closes the microphone on leaving the step", () => {
    const { onMicTest } = open({ mic: { level: 0, running: true, problem: null } });
    fireEvent.click(screen.getByTestId("hotkey-works"));
    expect(onMicTest).toHaveBeenLastCalledWith(false);
  });

  it("says why it cannot hear", () => {
    open({ mic: { level: 0, running: false, problem: "The microphone is muted." } });
    expect(screen.getByRole("alert").textContent).toContain("muted");
  });

  it("names the key as it is set, and says when another app has it", () => {
    open({ hotkey: "Ctrl+Shift+K" });
    expect(screen.getByTestId("mic-hint").textContent).toContain("Ctrl+Shift+K");
    cleanup();

    open({ hotkeyProblem: "Another app is using that hotkey." });
    expect(screen.getByTestId("mic-hint").textContent).toContain("Another app");
  });

  it("is driven by the core's frames", () => {
    const fake = fakeLink();
    render(<App link={fake.link} />);
    fake.deliver("setup.status", { ...atHotkey, remaining: ["name"] });
    fake.deliver("setup.status", { ...atHotkey });

    fireEvent.click(screen.getByRole("button", { name: "Test the microphone" }));
    expect(fake.sent).toContainEqual({ type: "mic.test", payload: { on: true } });

    fake.deliver("mic.level", { level: 0.7, running: true, problem: null });
    expect(level()).toBe("70");
  });
});
