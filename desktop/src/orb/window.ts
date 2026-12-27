/**
 * The orb's window: it draws what it is told, and can be clicked or moved.
 *
 * It has no connection to the core and sends nothing there. The main window tells
 * it the state and the level (`shell/orb.ts`), through `src-tauri/src/orb.rs`.
 */

import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";

import { OrbPlayer } from "./player";
import { painter } from "./shader";
import { ORB_VIEWS, appearanceFor, type OrbView } from "./state";

const canvas = document.getElementById("orb") as HTMLCanvasElement;
const hint = document.getElementById("moving");

const paint = painter(canvas);
if (paint === null) canvas.classList.add("flat");
const player = new OrbPlayer(paint ?? (() => undefined), {
  frame: (draw) => requestAnimationFrame(draw),
  cancel: (id) => {
    cancelAnimationFrame(id);
  },
});

let view: OrbView = "disconnected";
let level: number | null = null;
let moving = false;

function show(): void {
  canvas.dataset["state"] = view;
  const name = appearanceFor(view).label;
  if (canvas.getAttribute("aria-label") !== name) canvas.setAttribute("aria-label", name);
  if (!document.hidden) player.show(view, level);
}

const stillness = window.matchMedia("(prefers-reduced-motion: reduce)");
player.setStill(stillness.matches);
stillness.addEventListener("change", () => {
  player.setStill(stillness.matches);
});
document.addEventListener("visibilitychange", () => {
  if (document.hidden) player.sleep();
  else show();
});

interface Told {
  view: string;
  level: number | null;
}

function hear(told: Told): void {
  view = ORB_VIEWS.find((one) => one === told.view) ?? "disconnected";
  level = told.level;
  show();
}

// Asked for after listening, so that a state sent while this page was loading is
// not missed.
void listen<Told>("orb://state", ({ payload }) => {
  hear(payload);
})
  .then(() => invoke<Told | null>("orb_now"))
  .then((told) => {
    if (told !== null) hear(told);
  });

void listen<boolean>("orb://moving", ({ payload }) => {
  moving = payload;
  document.body.classList.toggle("moving", moving);
  if (hint !== null) hint.hidden = !moving;
});

document.addEventListener("pointerdown", (event) => {
  if (!moving) return;
  canvas.setPointerCapture(event.pointerId);
  void invoke("grab_orb");
});
document.addEventListener("pointermove", (event) => {
  if (moving && event.buttons === 1) void invoke("drag_orb");
});
document.addEventListener("pointerup", () => {
  void invoke(moving ? "drop_orb" : "open_scout");
});

show();
