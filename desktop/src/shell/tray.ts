/**
 * Tells the tray menu whether the microphone is off and the wake word on (F9 §4.3).
 *
 * The core is asked and then says so. A menu that kept its own idea of it is how a
 * muted microphone comes to look live.
 */

import type { UnknownFrame } from "../ipc";

export class TrayFollower {
  private muted = false;
  private wake = false;

  constructor(private readonly tell: (muted: boolean, wakeWord: boolean) => void) {}

  onFrame({ type, payload }: Pick<UnknownFrame, "type" | "payload">): void {
    if (type === "settings.changed") this.take(payload["key"], payload["value"]);
    else if (type === "settings.listed" && Array.isArray(payload["settings"])) {
      for (const row of payload["settings"] as unknown[]) {
        if (typeof row === "object" && row !== null && "key" in row && "value" in row) {
          this.take(row.key, row.value);
        }
      }
    } else return;
    this.tell(this.muted, this.wake);
  }

  private take(key: unknown, value: unknown): void {
    if (key === "mic.muted") this.muted = value === true;
    if (key === "wake_word") this.wake = typeof value === "string" && value !== "off";
  }
}
