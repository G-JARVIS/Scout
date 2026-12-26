/**
 * The plugins screen: what is installed, and what each one may touch (T2.3).
 *
 * `F10-plugin-system.md` §4.3 and AC2. Two rules shape this file:
 *
 * - **The permissions are shown in words, and the words come from the core.**
 *   The shell renders `permission_words`; it never maps a scope to a friendlier
 *   sentence of its own, because the core is what enforces the scope and the
 *   two must not be able to disagree.
 * - **The whole set or none of it** (§4.3). There is no checkbox per
 *   permission: a plugin granted half of what it asks for fails in ways its
 *   author never tested, and the user cannot be asked to predict which half.
 *
 * The buttons send; the core decides. Nothing here grants anything.
 */
import type { JSX } from "react";

import type { PluginRow } from "../ipc/generated";

export interface PluginsPanelProps {
  plugins: PluginRow[];
  /** Approve the exact set shown, or decline it. */
  onAnswer: (pluginId: string, granted: boolean) => void;
  onSetEnabled: (pluginId: string, enabled: boolean) => void;
  onRemove: (pluginId: string) => void;
  onRescan: () => void;
  onClose: () => void;
}

const WHAT_STATE_MEANS: Record<PluginRow["state"], string> = {
  loaded: "On",
  pending: "Waiting for you",
  disabled: "Off",
  error: "Will not load",
};

/** What the Guard does with each tier, in the words of `04-security-privacy.md`. */
const WHAT_TIER_MEANS: Record<number, string> = {
  0: "runs without asking",
  1: "runs without asking",
  2: "asks you first",
  3: "needs a click every time",
  4: "never runs",
};

export function PluginsPanel({
  plugins,
  onAnswer,
  onSetEnabled,
  onRemove,
  onRescan,
  onClose,
}: PluginsPanelProps): JSX.Element {
  return (
    <section
      data-testid="plugins-panel"
      aria-label="Plugins"
      className="absolute inset-4 overflow-y-auto rounded-xl bg-neutral-900/95 p-4 text-neutral-100 shadow-lg"
    >
      <header className="mb-3 flex items-center justify-between">
        <h2 className="text-sm font-medium">Plugins</h2>
        <span className="flex gap-2">
          <button type="button" onClick={onRescan} className="text-xs">
            Look again
          </button>
          <button type="button" aria-label="Close plugins" onClick={onClose} className="text-xs">
            Close
          </button>
        </span>
      </header>

      {plugins.length === 0 ? (
        <p data-testid="no-plugins" className="text-sm text-neutral-400">
          No plugins yet.
        </p>
      ) : (
        <ul className="flex flex-col gap-4">
          {plugins.map((plugin) => (
            <li key={plugin.plugin_id} data-testid={`plugin-${plugin.plugin_id}`}>
              <div className="flex items-baseline justify-between gap-3">
                <span className="text-sm">
                  {plugin.name}
                  <span className="ml-2 text-xs text-neutral-400">
                    {plugin.version} · {plugin.tools} {plugin.tools === 1 ? "tool" : "tools"}
                  </span>
                </span>
                <span className="shrink-0 text-xs text-neutral-300">
                  {WHAT_STATE_MEANS[plugin.state]}
                </span>
              </div>

              {plugin.problem === null ? null : (
                <p className="mt-1 text-xs text-amber-300">{plugin.problem}</p>
              )}

              {plugin.permission_words.length === 0 ? null : (
                <>
                  <p className="mt-2 text-xs text-neutral-400">
                    {plugin.state === "pending" ? "It is asking to:" : "It may:"}
                  </p>
                  <ul className="mt-1 list-disc pl-5 text-xs">
                    {plugin.permission_words.map((words) => (
                      <li key={words}>{words}</li>
                    ))}
                  </ul>
                </>
              )}

              {plugin.declared.length === 0 ? null : (
                <ul data-testid={`tools-${plugin.plugin_id}`} className="mt-2 text-xs">
                  {plugin.declared.map((tool) => (
                    <li key={tool.name}>
                      {tool.description}{" "}
                      <span className="text-neutral-400">
                        ({WHAT_TIER_MEANS[tool.risk_tier] ?? "asks you first"})
                      </span>
                    </li>
                  ))}
                </ul>
              )}

              {plugin.source === "builtin" ? null : (
                <p data-testid="unconfined" className="mt-2 text-xs text-amber-300">
                  This plugin runs inside Scout and can do anything you can on this computer, whatever
                  it lists here. Approve it only if you trust who wrote it.
                </p>
              )}

              <span className="mt-2 flex gap-2">
                {plugin.state === "pending" ? (
                  <>
                    <button
                      type="button"
                      aria-label={`Approve ${plugin.name}`}
                      onClick={() => {
                        onAnswer(plugin.plugin_id, true);
                      }}
                      className="rounded bg-neutral-700 px-2 py-1 text-xs"
                    >
                      Approve all of it
                    </button>
                    <button
                      type="button"
                      aria-label={`Decline ${plugin.name}`}
                      onClick={() => {
                        onAnswer(plugin.plugin_id, false);
                      }}
                      className="rounded px-2 py-1 text-xs text-neutral-300"
                    >
                      Not now
                    </button>
                  </>
                ) : null}

                {plugin.state === "loaded" || plugin.state === "disabled" ? (
                  <button
                    type="button"
                    aria-label={`${plugin.state === "loaded" ? "Turn off" : "Turn on"} ${plugin.name}`}
                    onClick={() => {
                      onSetEnabled(plugin.plugin_id, plugin.state !== "loaded");
                    }}
                    className="rounded bg-neutral-700 px-2 py-1 text-xs"
                  >
                    {plugin.state === "loaded" ? "Turn off" : "Turn on"}
                  </button>
                ) : null}

                {plugin.source === "builtin" ? null : (
                  <button
                    type="button"
                    aria-label={`Remove ${plugin.name}`}
                    onClick={() => {
                      onRemove(plugin.plugin_id);
                    }}
                    className="rounded px-2 py-1 text-xs text-neutral-300"
                  >
                    Remove
                  </button>
                )}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
