/**
 * The settings (F18): what each one is now, and changing it.
 *
 * It opens by a click, here or in the tray. No tool opens it, so no model can put a
 * user in front of a setting.
 */
import { useEffect, useRef, type JSX, type ReactNode } from "react";

import type { SettingsListedPayload } from "../ipc/generated";
import { SECTIONS, type Section } from "../shell/session";
import type { Settings } from "./controls";
import { General, type GeneralProps } from "./General";
import { Model, type ModelProps } from "./Model";
import { Modes, type ModesProps } from "./Modes";
import { Privacy, type PrivacyProps } from "./Privacy";
import { Voice, WakeWord } from "./Voice";

const NAMES: Record<Section, string> = {
  general: "General",
  voice: "Voice",
  wake: "Wake word",
  model: "Model",
  privacy: "Privacy",
  modes: "Modes",
  plugins: "Plugins",
};

type Without<Props> = Omit<Props, "settings">;

export interface SettingsScreenProps
  extends Without<GeneralProps>,
    Without<ModelProps>,
    Without<PrivacyProps>,
    Omit<ModesProps, "problem"> {
  section: Section;
  onSection: (section: Section) => void;
  /** Null until the core has said, and then there is nothing to show yet. */
  listed: SettingsListedPayload | null;
  connected: boolean;
  refused: Record<string, string>;
  onSet: (key: string, value: unknown) => void;
  /** F10's own panel. */
  plugins: ReactNode;
}

export function SettingsScreen({
  section,
  onSection,
  listed,
  connected,
  refused,
  onSet,
  plugins,
  ...rest
}: SettingsScreenProps): JSX.Element {
  const top = useRef<HTMLElement>(null);
  useEffect(() => {
    if (top.current !== null) top.current.scrollTop = 0;
  }, [section]);
  return (
    <section
      ref={top}
      data-testid="settings"
      aria-label="Settings"
      className="flex min-h-0 flex-1 flex-col overflow-y-auto"
    >
      <nav aria-label="Settings" className="flex shrink-0 flex-wrap gap-1 px-4 pt-3">
        {SECTIONS.map((each) => (
          <button
            key={each}
            type="button"
            aria-current={each === section ? "page" : undefined}
            onClick={() => {
              onSection(each);
            }}
            className="quick min-h-8 rounded-card border border-transparent px-3 text-label text-quiet hover:text-ink aria-[current=page]:border-edge aria-[current=page]:bg-raised aria-[current=page]:text-ink"
          >
            {NAMES[each]}
          </button>
        ))}
      </nav>
      {/* A section starts again when it is opened: nothing half typed stays behind. */}
      <div key={section} className="flex flex-col gap-8 p-4">
        <h2 className="text-title font-semibold">{NAMES[section]}</h2>
        {section === "plugins" ? (
          // The core asks about one whether or not it has listed the settings.
          plugins
        ) : listed === null || !connected ? (
          <p className="text-quiet">Scout is not running, so there is nothing to change yet.</p>
        ) : (
          <Body section={section} settings={{ listed, refused, set: onSet }} {...rest} />
        )}
      </div>
    </section>
  );
}

function Body({
  section,
  settings,
  ...rest
}: Without<GeneralProps> &
  Without<ModelProps> &
  Without<PrivacyProps> &
  Omit<ModesProps, "problem"> & {
    section: Exclude<Section, "plugins">;
    settings: Settings;
  }): JSX.Element {
  switch (section) {
    case "general":
      return <General settings={settings} {...rest} />;
    case "voice":
      return <Voice settings={settings} />;
    case "wake":
      return <WakeWord settings={settings} />;
    case "model":
      return <Model settings={settings} {...rest} />;
    case "privacy":
      return <Privacy settings={settings} {...rest} />;
    case "modes":
      return <Modes {...rest} problem={settings.refused["modes"]} />;
  }
}
