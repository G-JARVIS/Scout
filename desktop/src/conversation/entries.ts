/**
 * What was said and done since Scout was opened, as the main window shows it.
 *
 * Only what has arrived in this window: nothing is read back from the database, and
 * nothing here outlives the window. The action log is the record (F17); this is a
 * conversation.
 */

import { finishAction, startAction, NO_FILTER, type LogRow } from "../actions/log";
import type { ActionFinishedPayload, ActionStartedPayload } from "../ipc/generated";

export type Entry =
  | { kind: "you"; id: string; text: string; commandId: string | null }
  | { kind: "scout" | "problem"; id: string; text: string }
  | { kind: "did"; id: string; row: LogRow };

/** Older entries go. A window left open for a week is not a place to keep things. */
export const MOST = 200;

export function add(entries: Entry[], entry: Entry): Entry[] {
  return [...entries, entry].slice(-MOST);
}

export function started(entries: Entry[], payload: ActionStartedPayload, at: string): Entry[] {
  if (entries.some((entry) => entry.id === payload.action_id)) return entries;
  const [row] = startAction([], NO_FILTER, payload, at);
  return row === undefined ? entries : add(entries, { kind: "did", id: row.actionId, row });
}

export function finished(entries: Entry[], payload: ActionFinishedPayload): Entry[] {
  return entries.map((entry) => {
    if (entry.kind !== "did" || entry.id !== payload.action_id) return entry;
    const [row] = finishAction([entry.row], payload);
    return row === undefined ? entry : { ...entry, row };
  });
}

/** The core has gone: whatever was running is not running any more. */
export function stopped(entries: Entry[]): Entry[] {
  return entries.filter((entry) => entry.kind !== "did" || entry.row.status !== "running");
}

/** Dictated words were typed where the user wanted them, and are not repeated here. */
export function forgetDictated(entries: Entry[], commandId: string): Entry[] {
  return entries.filter((entry) => entry.kind !== "you" || entry.commandId !== commandId);
}

/** `set_volume` as a person would say it. The log keeps the exact name. */
export function toolWords(tool: string): string {
  const words = tool.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function outcomeWords({ status, confirmation }: LogRow): string {
  if (status === "running") return "Working";
  if (status === "ok") return "Done";
  if (status === "undone") return "Undone";
  if (status === "failed") return "Did not work";
  return confirmation === "denied" ? "You said no" : "Not allowed";
}
