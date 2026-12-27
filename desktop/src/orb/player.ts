/**
 * Keeps the orb drawn: once a frame while anything moves, and not at all otherwise.
 */

import { resting, step, still, type Drawn } from "./motion";
import type { OrbView } from "./state";

export interface Clock {
  /** Ask for the next frame. The number is milliseconds, as the browser counts. */
  frame(draw: (at: number) => void): number;
  cancel(id: number): void;
}

export class OrbPlayer {
  private view: OrbView = "disconnected";
  private heard = 0;
  private now: Drawn = resting("disconnected");
  private last: number | null = null;
  private waiting: number | null = null;
  private quiet = false;

  constructor(
    private readonly paint: (orb: Drawn) => void,
    private readonly clock: Clock,
  ) {}

  /** The state the core is in, and how loud it is there. */
  show(view: OrbView, level: number | null): void {
    this.view = view;
    this.heard = level ?? 0;
    this.wake();
  }

  /** Follow Windows' "animation effects" switch. */
  setStill(quiet: boolean): void {
    this.quiet = quiet;
    this.wake();
  }

  /** Stop until `show` is called again, because nobody can see it. */
  sleep(): void {
    if (this.waiting !== null) this.clock.cancel(this.waiting);
    this.waiting = null;
    this.last = null;
  }

  private wake(): void {
    if (this.quiet) {
      this.sleep();
      this.now = still(this.view);
      this.paint(this.now);
      return;
    }
    this.waiting ??= this.clock.frame(this.tick);
  }

  private readonly tick = (at: number): void => {
    this.waiting = null;
    const next = step(this.now, this.view, this.heard, (at - (this.last ?? at)) / 1000);
    const moved = this.last === null || !same(next, this.now);
    this.now = next;
    this.last = at;
    this.paint(next);
    // Amber and grey hold still, so once there, nothing has to be drawn again.
    if (moved) this.waiting = this.clock.frame(this.tick);
    else this.last = null;
  };
}

function same(a: Drawn, b: Drawn): boolean {
  return (Object.keys(a) as (keyof Drawn)[]).every((key) => Math.abs(a[key] - b[key]) < 0.0002);
}
