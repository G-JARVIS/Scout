import type { JSX } from "react";

import { Choice, Group, TextSetting, Toggle, valueOf, type Settings } from "./controls";
import { HotkeyField } from "./HotkeyField";

export interface GeneralProps {
  settings: Settings;
  /** Why Windows did not give Scout the stored key, or null. */
  hotkeyProblem: string | null;
  onHotkey: (combination: string) => Promise<void>;
}

export function General({ settings, hotkeyProblem, onHotkey }: GeneralProps): JSX.Element {
  const hotkey = valueOf(settings, "hotkey");
  return (
    <>
      <Group title="You">
        <TextSetting settings={settings} of="profile.display_name" label="What Scout calls you" />
        <Choice
          settings={settings}
          of="timezone"
          label="Time zone"
          options={Intl.supportedValuesOf("timeZone").map((zone) => ({ value: zone, label: zone }))}
        />
      </Group>
      <Group title="Keys and looks">
        <HotkeyField
          value={typeof hotkey === "string" ? hotkey : ""}
          problem={settings.refused["hotkey"] ?? hotkeyProblem ?? undefined}
          onChange={onHotkey}
        />
        <Choice
          settings={settings}
          of="theme"
          label="Theme"
          options={[
            { value: "dark", label: "Dark" },
            { value: "light", label: "Light" },
            { value: "system", label: "Same as Windows" },
          ]}
        />
      </Group>
      <Group title="When Scout starts">
        <Toggle settings={settings} of="start_at_login" label="Start when I sign in" />
        <Toggle
          settings={settings}
          of="start_minimised"
          label="Start with the window closed"
          help="Only the orb is shown. Click the icon in the tray to open Scout."
        />
        <Choice
          settings={settings}
          of="briefing"
          label="Briefing about the day"
          options={[
            { value: "on", label: "Shown and read aloud" },
            { value: "silent", label: "Shown only" },
            { value: "off", label: "Off" },
          ]}
        />
      </Group>
      <Group title="Extras">
        <Toggle
          settings={settings}
          of="suggestions"
          label="Suggest a next step"
          help="One offer after some commands. Nothing happens unless you say yes."
        />
        <Choice
          settings={settings}
          of="update_channel"
          label="New versions"
          options={[
            { value: "stable", label: "When they are ready" },
            { value: "beta", label: "Early, with rough edges" },
          ]}
        />
      </Group>
    </>
  );
}
