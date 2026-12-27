/**
 * How the orb moves: numbers only, and no drawing (08-design-system.md §4 and §5).
 *
 * Each state is a set of targets, and the orb is always on its way to one. So a
 * state that arrives halfway through a change bends it, and nothing jumps.
 */

import type { OrbView } from "./state";

/** What the shader is given, every value from 0 to 1 unless it says otherwise. */
export interface Drawn {
  /** Radius, where 1 is the largest resting size. */
  size: number;
  bright: number;
  /** 0 is all blue, 1 is all violet, and 0.5 is both. */
  hue: number;
  /** The colour of a question. */
  amber: number;
  /** The colour of a core that is not there. */
  grey: number;
  /** An arc of light that travels round the edge while something is being done. */
  ring: number;
  /** How loud it is, smoothed. */
  level: number;
  /** How far the surface has turned. Grows for as long as it turns. */
  turned: number;
  /** Where in a breath it is, in radians. */
  breath: number;
}

interface Target {
  size: number;
  bright: number;
  hue: number;
  amber: number;
  grey: number;
  ring: number;
  /** Turns a second. */
  speed: number;
  breathes: boolean;
  follows: boolean;
}

const RESTING: Target = {
  size: 0.78,
  bright: 0.55,
  hue: 0.5,
  amber: 0,
  grey: 0,
  ring: 0,
  speed: 0.05,
  breathes: true,
  follows: false,
};

const AWAKE: Target = { ...RESTING, size: 0.92, bright: 1, breathes: false };

export const TARGETS: Record<OrbView, Target> = {
  idle: RESTING,
  listening: { ...AWAKE, hue: 0.3, speed: 0.12, follows: true },
  transcribing: { ...AWAKE, size: 0.86, hue: 0.2, speed: 0.3 },
  thinking: { ...AWAKE, size: 0.86, hue: 0.9, speed: 0.22 },
  acting: { ...AWAKE, size: 0.86, speed: 0.22, ring: 1 },
  confirming: { ...AWAKE, amber: 1, speed: 0 },
  speaking: { ...AWAKE, hue: 0.7, speed: 0.12, follows: true },
  disconnected: { ...RESTING, grey: 1, bright: 0.6, speed: 0, breathes: false },
};

/** 250 ms from one state to the next, as §5 says: by then 95% of the way is done. */
const SETTLE = 0.25 / 3;
/** Quick to rise with a voice, and slower to fall, so that it does not flicker. */
const RISE = 0.05;
const FALL = 0.14;
/** Seconds to one breath. */
const BREATH = 4.5;

const EASED = ["size", "bright", "hue", "amber", "grey", "ring"] as const;

export function resting(view: OrbView): Drawn {
  const { size, bright, hue, amber, grey, ring } = TARGETS[view];
  return { size, bright, hue, amber, grey, ring, level: 0, turned: 0, breath: 0 };
}

/** The orb a moment later. `seconds` is since the last frame. */
export function step(now: Drawn, view: OrbView, heard: number, seconds: number): Drawn {
  const target = TARGETS[view];
  // A tab that slept hands over minutes at once; the orb carries on, not jumps.
  const dt = Math.min(Math.max(seconds, 0), 0.1);
  const next = { ...now };
  for (const key of EASED) next[key] = toward(now[key], target[key], SETTLE, dt);
  const level = target.follows ? clamp(heard) : 0;
  next.level = toward(now.level, level, level > now.level ? RISE : FALL, dt);
  next.turned = now.turned + target.speed * dt;
  // It ends the breath it is in, so that nothing snaps back when a command begins.
  const breathing = target.breathes || Math.sin(now.breath) > 0.02;
  next.breath = breathing ? (now.breath + (2 * Math.PI * dt) / BREATH) % (2 * Math.PI) : 0;
  return next;
}

/** The same state for somebody who wants no movement: colour and brightness only. */
export function still(view: OrbView): Drawn {
  return resting(view);
}

function toward(from: number, to: number, time: number, dt: number): number {
  return to + (from - to) * Math.exp(-dt / time);
}

function clamp(level: number): number {
  return Number.isFinite(level) ? Math.min(1, Math.max(0, level)) : 0;
}
