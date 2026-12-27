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
    <div className="mb-4 border-b border-hairline pb-3 text-label">
      <p className="text-label text-quiet" data-testid="provider-name">
        Model: {provider.name ?? "none set up"}
      </p>
      <Switch
        name="Keep my words on this laptop"
        on={provider.offline}
        onChange={(on) => {
          onSetting("offline", on);
        }}
      />
      <p className="text-label text-quiet">
        Uses the model in Ollama and transcribes speech here. Searching the web or opening a site
        still uses the internet.
      </p>
      {provider.note === null ? null : (
        <p className="mt-1 text-label text-asking">{provider.note}</p>
      )}
      {problem === "" ? null : (
        <p role="alert" className="mt-1 text-label text-asking">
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
        className={`rounded-full border px-2 text-label ${on ? "accent border-transparent" : "border-edge bg-raised"}`}
      >
        {on ? "On" : "Off"}
      </span>
    </button>
  );
}
