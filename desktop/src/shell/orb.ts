/**
 * Tells the orb's window what the core is doing, and where to be (F9 §4).
 *
 * Straight from the connection, and not through React: twenty levels a second are
 * for the orb and nothing else, and the main window may be hidden.
 */

import type { UnknownFrame } from "../ipc";
import { ORB_VIEWS, type OrbView } from "../orb/state";

export interface OrbWindow {
  show(view: OrbView, level: number | null): void;
  /** Where its top left corner goes, in the screen's own pixels. Null is the usual corner. */
  place(at: [number, number] | null): void;
}

export class OrbFollower {
  private placed = false;

  constructor(private readonly orb: OrbWindow) {}

  /** The core has gone, or is not there yet: it must not look like a resting one. */
  onConnection(running: boolean): void {
    this.orb.show(running ? "idle" : "disconnected", null);
    // Without a core nobody can say where it was, and it has to be somewhere.
    if (!running && !this.placed) this.orb.place(null);
  }

  onFrame({ type, payload }: Pick<UnknownFrame, "type" | "payload">): void {
    if (type === "state.changed") {
      const view = ORB_VIEWS.find((one) => one === payload["state"]);
      const level = payload["level"];
      if (view !== undefined) this.orb.show(view, typeof level === "number" ? level : null);
    }
    if (type === "settings.listed" && !this.placed) {
      this.placed = true;
      this.orb.place(positionIn(payload["settings"]));
    }
  }
}

function positionIn(settings: unknown): [number, number] | null {
  if (!Array.isArray(settings)) return null;
  for (const row of settings as unknown[]) {
    if (typeof row !== "object" || row === null || !("key" in row) || !("value" in row)) continue;
    if (row.key !== "orb_position" || !Array.isArray(row.value)) continue;
    const [x, y] = row.value as unknown[];
    if (Number.isInteger(x) && Number.isInteger(y)) return [x as number, y as number];
  }
  return null;
}
