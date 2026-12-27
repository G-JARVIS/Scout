/**
 * The push-to-talk key: Windows gives it, and the core remembers it (F18).
 *
 * Windows is asked first. A key another app holds is then refused before it is
 * written down, and the user keeps the one they had.
 */

import type { UnknownFrame } from "../ipc";

export class Hotkey {
  /** What the core has written down, once it has said so. */
  private stored: string | null = null;

  /** Why the stored key could not be taken, when it could not. */
  problem: string | null = null;
  private readonly listeners = new Set<(problem: string | null) => void>();

  constructor(private readonly take: (combination: string) => Promise<unknown>) {}

  /** Change it. Rejects with a sentence to show, and then nothing has changed. */
  async change(combination: string, save: (combination: string) => unknown): Promise<void> {
    await this.take(combination);
    this.say(null);
    save(combination);
  }

  /** Follow what the core says the key is, at the start and after every change. */
  onFrame(frame: Pick<UnknownFrame, "type" | "payload">): void {
    const said = hotkeyIn(frame);
    if (said !== null) this.stored = said;
    // A refused change may have been this one: go back to the key that is stored.
    const refused = frame.type === "error" && frame.payload["code"] === "setting_refused";
    if (this.stored === null || (said === null && !refused)) return;
    void this.take(this.stored).then(
      () => {
        this.say(null);
      },
      (error: unknown) => {
        this.say(String(error));
      },
    );
  }

  /** Hear whether the key works, now and after every change. */
  onProblem(listener: (problem: string | null) => void): () => void {
    this.listeners.add(listener);
    listener(this.problem);
    return () => this.listeners.delete(listener);
  }

  private say(problem: string | null): void {
    this.problem = problem;
    for (const listener of this.listeners) listener(problem);
  }
}

function hotkeyIn({ type, payload }: Pick<UnknownFrame, "type" | "payload">): string | null {
  if (type === "settings.changed" && payload["key"] === "hotkey") return text(payload["value"]);
  if (type !== "settings.listed" || !Array.isArray(payload["settings"])) return null;
  for (const row of payload["settings"] as unknown[]) {
    if (typeof row === "object" && row !== null && "key" in row && row.key === "hotkey") {
      return "value" in row ? text(row.value) : null;
    }
  }
  return null;
}

function text(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}
