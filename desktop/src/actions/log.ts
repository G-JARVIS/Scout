// The rows of the action log, and how a frame changes them (T3.2).
//
// `F17-action-log-and-undo.md` §4. The core owns the log: it filters, it pages,
// and it says what may be undone. What is here is the list on screen -- a page
// the core sent, with whatever is running right now on top of it.

import type { ActionFinishedPayload, ActionStartedPayload } from "../ipc/generated";

type Outcome = ActionFinishedPayload["status"];
type Confirmation = ActionFinishedPayload["confirmation"];

export interface LogRow {
  actionId: string;
  createdAt: string;
  pluginId: string;
  tool: string;
  /** As stored: a sensitive value is already `***`, and there is nothing behind it. */
  args: Record<string, unknown>;
  tier: number;
  /** Null while it runs: nobody can say yet how it was allowed. */
  confirmation: Confirmation | null;
  status: Outcome | "running";
  error: string | null;
  undoable: boolean;
  /** The action this row took back, if it is an undo. */
  undoes: string | null;
}

export interface LogFilter {
  status: Outcome | null;
  pluginId: string | null;
  /** `YYYY-MM-DD`, a day where the user is. */
  day: string | null;
}

export const NO_FILTER: LogFilter = { status: null, pluginId: null, day: null };

export const OUTCOMES: readonly Outcome[] = ["ok", "failed", "refused", "undone"];
const CONFIRMATIONS: readonly Confirmation[] = ["none", "voice", "click", "typed", "denied"];

/** What a page that was asked for is for. `stale` is for a filter since changed. */
export type PageKind = "first" | "more" | "stale";

/** The filter as the core wants it: what is not set is not sent. */
export function wireFilter(filter: LogFilter): Record<string, unknown> {
  return {
    ...(filter.status === null ? {} : { status: filter.status }),
    ...(filter.pluginId === null ? {} : { plugin_id: filter.pluginId }),
    ...(filter.day === null ? {} : { day: filter.day }),
  };
}

export function isOutcome(value: unknown): value is Outcome {
  return OUTCOMES.some((outcome) => outcome === value);
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Read one row of a `query.result`, or null if it is not one.
 *
 * `rows` is typed as plain objects in the protocol, because each resource has
 * its own shape, so this is where the shape is checked. A row that does not
 * parse is left out rather than drawn half empty.
 */
export function parseRow(raw: Record<string, unknown>): LogRow | null {
  const { action_id, created_at, plugin_id, tool, args, risk_tier, error, undoable, undoes } = raw;
  const confirmation = CONFIRMATIONS.find((known) => known === raw["confirmation"]);
  const status = raw["status"];
  if (
    typeof action_id !== "string" ||
    typeof created_at !== "string" ||
    typeof plugin_id !== "string" ||
    typeof tool !== "string" ||
    typeof risk_tier !== "number" ||
    typeof undoable !== "boolean" ||
    !isObject(args) ||
    !isOutcome(status) ||
    confirmation === undefined
  ) {
    return null;
  }
  return {
    actionId: action_id,
    createdAt: created_at,
    pluginId: plugin_id,
    tool,
    args,
    tier: risk_tier,
    confirmation,
    status,
    error: typeof error === "string" ? error : null,
    undoable,
    undoes: typeof undoes === "string" ? undoes : null,
  };
}

/** Put a page on screen: in place of what was there, or after it. */
export function landPage(
  rows: LogRow[],
  raw: Record<string, unknown>[],
  page: "first" | "more",
): LogRow[] {
  const parsed = raw.map(parseRow).filter((row) => row !== null);
  const listed = new Set(parsed.map((row) => row.actionId));
  // What is running has no row in the store yet, so the page cannot hold it.
  const kept = page === "more" ? rows : rows.filter((row) => row.status === "running");
  const before = kept.filter((row) => !listed.has(row.actionId));
  return [...before, ...parsed];
}

/**
 * A tool has started: a row appears.
 *
 * Not while the list is filtered. Whether a call that has not ended will match
 * is a question for the core, which answers it the next time it is asked.
 */
export function startAction(
  rows: LogRow[],
  filter: LogFilter,
  started: ActionStartedPayload,
  at: string,
): LogRow[] {
  const filtered = filter.status !== null || filter.pluginId !== null || filter.day !== null;
  if (filtered || rows.some((row) => row.actionId === started.action_id)) return rows;
  const row: LogRow = {
    actionId: started.action_id,
    createdAt: at,
    pluginId: started.plugin_id,
    tool: started.tool,
    args: started.args,
    tier: started.risk_tier,
    confirmation: null,
    status: "running",
    error: null,
    undoable: false,
    undoes: null,
  };
  return [row, ...rows];
}

/** A tool has ended, or an action has been taken back: its row says so. */
export function finishAction(rows: LogRow[], finished: ActionFinishedPayload): LogRow[] {
  return rows.map((row) =>
    row.actionId === finished.action_id
      ? {
          ...row,
          status: finished.status,
          confirmation: finished.confirmation,
          error: finished.error,
          undoable: finished.undoable,
        }
      : row,
  );
}

/** The arguments as one line of text. Never markup: they may be anybody's words. */
export function argsText(args: Record<string, unknown>): string {
  return Object.entries(args)
    .map(([name, value]) => `${name}: ${typeof value === "string" ? value : JSON.stringify(value)}`)
    .join(", ");
}

/** The time of a row, in the laptop's own zone. */
export function timeText(iso: string): string {
  const at = new Date(iso);
  return Number.isNaN(at.getTime())
    ? ""
    : at.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export const OUTCOME_WORDS: Record<LogRow["status"], string> = {
  running: "running",
  ok: "done",
  failed: "failed",
  refused: "refused",
  undone: "undone",
};

export const CONFIRMATION_WORDS: Record<Confirmation, string> = {
  none: "not asked",
  voice: "yes, by voice",
  click: "clicked",
  typed: "typed yes",
  denied: "not allowed",
};
