// Where the user's words go, and the switch that keeps them here (F22, T3.15).

import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import App from "../App";
import type { UnknownFrame } from "../ipc";
import type { ProviderChangedPayload } from "../ipc/generated";
import type { CoreLink } from "../shell/link";
import { whereText } from "./where";

const CLOUD: ProviderChangedPayload = {
  name: "gemini/gemini-2.5-flash",
  local: false,
  speech_local: true,
  offline: false,
  note: null,
};
const HERE: ProviderChangedPayload = {
  ...CLOUD,
  name: "ollama/qwen3:4b on this laptop",
  local: true,
  offline: true,
};

function frame(type: string, payload: object): UnknownFrame {
  return {
    protocol: "1.0",
    id: "44444444-4444-4444-8444-444444444444",
    ts: "2026-12-27T09:15:00Z",
    corr_id: null,
    type,
    payload: { ...payload },
  };
}

function app(): {
  sent: [string, unknown][];
  arrives: (type: string, payload: object) => void;
  stops: () => void;
} {
  let hear: (frame: UnknownFrame) => void = () => undefined;
  let status: Parameters<CoreLink["onStatus"]>[0] = () => undefined;
  const sent: [string, unknown][] = [];
  const link: CoreLink = {
    onFrame: (listener) => {
      // The reminder listener is added second, and hears nothing here.
      hear = listener;
      return () => undefined;
    },
    onStatus: (listener) => {
      status = listener;
      return () => undefined;
    },
    send: (type, payload) => {
      sent.push([type, payload]);
      return undefined;
    },
  };
  render(<App link={link} />);
  act(() => {
    status({ state: "running", port: 1 });
  });
  act(() => {
    hear(frame("settings.listed", { settings: [{ key: "offline", value: false, applies: "now" }], providers: [] }));
  });
  fireEvent.click(screen.getByRole("button", { name: "Settings" }));
  fireEvent.click(screen.getByRole("button", { name: "Model" }));
  return {
    sent,
    arrives: (type, payload) => {
      act(() => {
        hear(frame(type, payload));
      });
    },
    stops: () => {
      act(() => {
        status({ state: "failed", reason: "it stopped" });
      });
    },
  };
}

describe("the line under the orb", () => {
  it.each([
    [HERE, "On this laptop only"],
    [CLOUD, "Sent to Google Gemini"],
    [{ ...CLOUD, speech_local: false }, "Sent to Google Gemini. Voice goes to Groq"],
    [{ ...CLOUD, name: "groq/llama", speech_local: false }, "Sent to Groq"],
    [{ ...HERE, offline: false, speech_local: false }, "Voice goes to Groq, the rest stays here"],
    [{ ...CLOUD, name: null }, "No model set up"],
    [{ ...CLOUD, name: null, speech_local: false }, "No model set up. Voice goes to Groq"],
  ])("%o reads %s", (provider, text) => {
    expect(whereText(provider)).toBe(text);
  });

  it("AC7: an Ollama on another computer is never shown as here", () => {
    const away = { ...CLOUD, name: "ollama/qwen3:4b at 192.168.1.5:11434" };
    expect(whereText(away)).toBe("Sent to Ollama at 192.168.1.5:11434");
  });

  it("promises nothing before the core has said, or after it has gone", () => {
    const shell = app();
    expect(screen.queryByTestId("where-it-goes")).toBeNull();

    shell.arrives("provider.changed", HERE);
    expect(screen.getByTestId("where-it-goes").textContent).toBe("On this laptop only");

    shell.stops();
    expect(screen.queryByTestId("where-it-goes")).toBeNull();
  });
});

describe("the switch", () => {
  const theSwitch = (): HTMLElement =>
    screen.getByRole("switch", { name: /Keep my words on this laptop/ });

  it("AC8: the panel names the provider", () => {
    app().arrives("provider.changed", CLOUD);
    expect(screen.getByTestId("provider-name").textContent).toContain("gemini/gemini-2.5-flash");
  });

  it("moves when the core says so, and not when it is clicked", () => {
    const shell = app();
    shell.arrives("provider.changed", CLOUD);

    fireEvent.click(theSwitch());
    expect(shell.sent).toContainEqual(["settings.set", { key: "offline", value: true }]);
    expect(theSwitch().getAttribute("aria-checked")).toBe("false");

    shell.arrives("settings.listed", {
      settings: [{ key: "offline", value: true, applies: "now" }],
      providers: [],
    });
    shell.arrives("provider.changed", { ...HERE, note: "This laptop has 8 GB of memory." });
    expect(theSwitch().getAttribute("aria-checked")).toBe("true");
    expect(screen.getByText(/8 GB of memory/)).toBeTruthy();
  });

  it("AC5: a refusal is shown and the switch stays off", () => {
    const shell = app();
    shell.arrives("provider.changed", CLOUD);
    shell.arrives("error", {
      code: "provider_unavailable",
      message: "Ollama is not running on this laptop.",
      command_id: null,
      retryable: true,
    });

    expect(screen.getByRole("alert").textContent).toContain("not running");
    expect(theSwitch().getAttribute("aria-checked")).toBe("false");
  });
});
