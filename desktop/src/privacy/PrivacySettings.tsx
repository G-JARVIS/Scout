/**
 * The switches about the user's words, and about offers (F22, T3.15; F21, T3.13).
 *
 * A switch shows what the core last said and not what was clicked: turning
 * offline mode on can be refused, and one that moved by itself would then be
 * lying about where the words go.
 */
import type { JSX } from "react";

import type { ProviderChangedPayload } from "../ipc/generated";

export interface PrivacySettingsProps {
  provider: ProviderChangedPayload | null;
  /** Why the last switch was refused, in the core's words. */
  problem: string;
  /** Null until the core has said. */
  suggestionsOn: boolean | null;
  onSetting: (key: string, value: boolean) => void;
}

export function PrivacySettings({
  provider,
  problem,
  suggestionsOn,
  onSetting,
}: PrivacySettingsProps): JSX.Element | null {
  if (provider === null) return null;
  return (
    <div className="mb-4 border-b border-neutral-700 pb-3 text-sm">
      <p className="text-xs text-neutral-400" data-testid="provider-name">
        Model: {provider.name ?? "none set up"}
      </p>
      <Switch
        name="Keep my words on this laptop"
        on={provider.offline}
        onChange={(on) => {
          onSetting("offline", on);
        }}
      />
      <p className="text-xs text-neutral-400">
        Uses the model in Ollama and transcribes speech here. Searching the web or opening a site
        still uses the internet.
      </p>
      {provider.note === null ? null : (
        <p className="mt-1 text-xs text-amber-300">{provider.note}</p>
      )}
      {problem === "" ? null : (
        <p role="alert" className="mt-1 text-xs text-amber-300">
          {problem}
        </p>
      )}
      {suggestionsOn === null ? null : (
        <Switch
          name="Suggest a next step"
          on={suggestionsOn}
          onChange={(on) => {
            onSetting("suggestions", on);
          }}
        />
      )}
    </div>
  );
}

export function Switch({
  name,
  on,
  onChange,
}: {
  name: string;
  on: boolean;
  onChange: (on: boolean) => void;
}): JSX.Element {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      onClick={() => {
        onChange(!on);
      }}
      className="my-1 flex w-full items-center justify-between gap-3 text-left"
    >
      <span>{name}</span>
      <span
        className={`rounded-full px-2 py-0.5 text-xs ${on ? "bg-sky-700 text-white" : "bg-neutral-700 text-neutral-200"}`}
      >
        {on ? "On" : "Off"}
      </span>
    </button>
  );
}
