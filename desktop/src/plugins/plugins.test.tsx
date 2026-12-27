// Tests for the plugins screen (F10 §4.3, AC2, AC5).
//
// What they check is consent, not layout: that the user is shown what a plugin
// may touch in words rather than scope strings, that approving sends the whole
// declared set with the request it answers, and that a built-in cannot be
// removed by a click meant for a plugin the user installed.

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { PluginRow } from "../ipc/generated";
import { INITIAL, reduce } from "../shell/session";
import { PluginsPanel } from "./PluginsPanel";

function plugin(overrides: Partial<PluginRow> = {}): PluginRow {
  return {
    plugin_id: "portal",
    name: "College portal",
    version: "1.0.0",
    source: "local",
    state: "pending",
    permissions: ["browser.open"],
    permission_words: ["Open pages in your browser"],
    tools: 2,
    declared: [
      { name: "open_portal", description: "Open the college portal", risk_tier: 0 },
      { name: "hand_in", description: "Hand in an assignment", risk_tier: 3 },
    ],
    problem: null,
    ...overrides,
  };
}

function panel(rows: PluginRow[]) {
  const onAnswer = vi.fn<(pluginId: string, granted: boolean) => void>();
  const onSetEnabled = vi.fn<(pluginId: string, enabled: boolean) => void>();
  const onRemove = vi.fn<(pluginId: string) => void>();
  render(
    <PluginsPanel
      plugins={rows}
      onAnswer={onAnswer}
      onSetEnabled={onSetEnabled}
      onRemove={onRemove}
      onRescan={vi.fn()}
    />,
  );
  return { onAnswer, onSetEnabled, onRemove };
}

describe("the approval screen", () => {
  it("shows what a plugin may touch in words, never the scope", () => {
    panel([plugin()]);

    expect(screen.getByText("Open pages in your browser")).toBeTruthy();
    expect(screen.queryByText("browser.open")).toBeNull();
  });

  it("says that a plugin the user installed can do anything they can", () => {
    // The permissions are what it says it needs. It runs inside Scout, so they
    // are not a wall around it, and the screen must not suggest that they are.
    panel([plugin()]);

    expect(screen.getByTestId("unconfined").textContent).toMatch(/anything you can/i);
  });

  it("does not say it of the ones Scout ships", () => {
    panel([plugin({ source: "builtin", state: "loaded" })]);

    expect(screen.queryByTestId("unconfined")).toBeNull();
  });

  it("lists each tool with what happens before it runs", () => {
    panel([plugin()]);

    const tools = screen.getByTestId("tools-portal").textContent;
    expect(tools).toContain("Open the college portal");
    expect(tools).toContain("runs without asking");
    expect(tools).toContain("Hand in an assignment");
    expect(tools).toContain("needs a click every time");
  });

  it("offers the whole set or none of it", () => {
    // §4.3: no checkbox per permission. A plugin granted half of what it asks
    // for fails in ways its author never tested.
    panel([plugin()]);

    expect(screen.getByLabelText("Approve College portal").textContent).toBe("Approve all of it");
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  it("asks the core to approve, and approves nothing itself", () => {
    const { onAnswer } = panel([plugin()]);

    fireEvent.click(screen.getByLabelText("Approve College portal"));

    expect(onAnswer).toHaveBeenCalledWith("portal", true);
  });

  it("lets the user decline", () => {
    const { onAnswer } = panel([plugin()]);

    fireEvent.click(screen.getByLabelText("Decline College portal"));

    expect(onAnswer).toHaveBeenCalledWith("portal", false);
  });

  it("names why a plugin is not loaded", () => {
    panel([plugin({ state: "pending", problem: "Since you approved this plugin: tools.py changed." })]);

    expect(screen.getByText(/tools\.py changed/)).toBeTruthy();
  });

  it("turns a loaded plugin off and a disabled one on", () => {
    const { onSetEnabled } = panel([plugin({ state: "loaded" })]);
    fireEvent.click(screen.getByLabelText("Turn off College portal"));
    expect(onSetEnabled).toHaveBeenCalledWith("portal", false);

    const again = panel([plugin({ state: "disabled" })]);
    fireEvent.click(screen.getByLabelText("Turn on College portal"));
    expect(again.onSetEnabled).toHaveBeenCalledWith("portal", true);
  });

  it("does not offer to remove a plugin Scout ships with", () => {
    panel([plugin({ source: "builtin", state: "loaded", name: "Apps" })]);

    expect(screen.queryByLabelText("Remove Apps")).toBeNull();
    expect(screen.getByLabelText("Turn off Apps")).toBeTruthy();
  });

  it("says so when there is nothing installed", () => {
    panel([]);

    expect(screen.getByTestId("no-plugins").textContent).toBe("No plugins yet.");
  });
});

describe("what the shell does with the core's plugin messages", () => {
  it("keeps the list the core sent", () => {
    const rows = [plugin()];

    const state = reduce(INITIAL, {
      kind: "frame",
      frame: { type: "plugins.listed", payload: { plugins: rows } } as never,
    });

    expect(state.plugins).toEqual(rows);
  });

  it("opens the screen when the core asks about a plugin", () => {
    const requestId = crypto.randomUUID();

    const state = reduce(INITIAL, {
      kind: "frame",
      frame: {
        type: "plugin.permission.requested",
        payload: {
          request_id: requestId,
          plugin_id: "portal",
          name: "College portal",
          version: "1.0.0",
          source: "local",
          permissions: ["browser.open"],
          permission_words: ["Open pages in your browser"],
          tools: [],
        },
      } as never,
    });

    expect(state.open).toBe("settings");
    expect(state.section).toBe("plugins");
    expect(state.pluginRequests["portal"]).toBe(requestId);
  });

  it("spends the request once it has been answered", () => {
    // A second click must not answer the same screen twice.
    const asked = reduce(INITIAL, {
      kind: "frame",
      frame: {
        type: "plugin.permission.requested",
        payload: {
          request_id: crypto.randomUUID(),
          plugin_id: "portal",
          name: "College portal",
          version: "1.0.0",
          source: "local",
          permissions: ["browser.open"],
          permission_words: ["Open pages in your browser"],
          tools: [],
        },
      } as never,
    });

    const answered = reduce(asked, { kind: "plugins.answered", pluginId: "portal" });

    expect(answered.pluginRequests["portal"]).toBeUndefined();
  });
});
