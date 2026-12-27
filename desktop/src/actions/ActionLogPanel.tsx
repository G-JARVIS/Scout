/**
 * The action log: everything Scout did, was refused or was told not to do (T3.2).
 *
 * `F17-action-log-and-undo.md` §4. The panel decides nothing. The core says
 * which rows there are, which can be undone and whether the log adds up; an
 * undo is a request like any other, and the Guard may still ask about it.
 */
import type { JSX } from "react";

import type { ActionsVerifiedPayload, PluginRow } from "../ipc/generated";
import {
  CONFIRMATION_WORDS,
  OUTCOMES,
  OUTCOME_WORDS,
  argsText,
  isOutcome,
  timeText,
  type LogFilter,
  type LogRow,
} from "./log";

export interface ActionLogPanelProps {
  rows: LogRow[];
  filter: LogFilter;
  /** The plugins Scout has, for the filter. One since removed is found in the rows. */
  plugins: PluginRow[];
  loading: boolean;
  /** Whether there are older rows to ask for. */
  more: boolean;
  /** Why the last thing asked for was not done. */
  note: string;
  check: ActionsVerifiedPayload | "checking" | null;
  onFilter: (filter: LogFilter) => void;
  onMore: () => void;
  onUndo: (actionId: string) => void;
  onVerify: () => void;
  onClose: () => void;
}

const FIELD = "rounded bg-neutral-800 px-2 py-1 text-xs [color-scheme:dark]";

export function ActionLogPanel({
  rows,
  filter,
  plugins,
  loading,
  more,
  note,
  check,
  onFilter,
  onMore,
  onUndo,
  onVerify,
  onClose,
}: ActionLogPanelProps): JSX.Element {
  const known = [
    ...new Set([
      ...plugins.map((plugin) => plugin.plugin_id),
      ...rows.map((row) => row.pluginId),
      ...(filter.pluginId === null ? [] : [filter.pluginId]),
    ]),
  ].sort();

  return (
    <section
      data-testid="action-log"
      aria-label="Action log"
      className="absolute inset-x-4 bottom-4 max-h-[80vh] overflow-y-auto rounded-xl bg-neutral-900/95 p-4 text-neutral-100 shadow-lg"
    >
      <header className="mb-2 flex items-center justify-between">
        <h2 className="text-sm font-medium">What Scout did</h2>
        <button type="button" aria-label="Close action log" onClick={onClose} className="text-xs">
          Close
        </button>
      </header>

      <div className="mb-3 flex flex-wrap gap-2">
        <select
          aria-label="Show results"
          value={filter.status ?? ""}
          onChange={(event) => {
            const { value } = event.target;
            onFilter({ ...filter, status: isOutcome(value) ? value : null });
          }}
          className={FIELD}
        >
          <option value="">Every result</option>
          {OUTCOMES.map((outcome) => (
            <option key={outcome} value={outcome}>
              {OUTCOME_WORDS[outcome]}
            </option>
          ))}
        </select>
        <select
          aria-label="Show plugin"
          value={filter.pluginId ?? ""}
          onChange={(event) => {
            onFilter({ ...filter, pluginId: event.target.value || null });
          }}
          className={FIELD}
        >
          <option value="">Every plugin</option>
          {known.map((pluginId) => (
            <option key={pluginId} value={pluginId}>
              {pluginId}
            </option>
          ))}
        </select>
        <input
          type="date"
          aria-label="Show day"
          value={filter.day ?? ""}
          onChange={(event) => {
            onFilter({ ...filter, day: event.target.value || null });
          }}
          className={FIELD}
        />
      </div>

      <p role="status" data-testid="log-note" className="sticky top-0 bg-neutral-900 text-sm text-amber-300 not-empty:mb-2">
        {note}
      </p>

      {rows.length === 0 ? (
        <p data-testid="no-actions" className="text-sm text-neutral-400">
          {loading ? "Reading the log…" : "Nothing to show."}
        </p>
      ) : (
        <ul className="flex flex-col gap-3">
          {rows.map((row) => (
            <Row key={row.actionId} row={row} onUndo={onUndo} />
          ))}
        </ul>
      )}

      {!more ? null : (
        <button
          type="button"
          disabled={loading}
          onClick={onMore}
          className="mt-3 text-xs text-neutral-300 disabled:text-neutral-400"
        >
          Show older
        </button>
      )}

      <footer className="mt-3 flex items-start gap-3 border-t border-neutral-800 pt-3 text-xs">
        <button
          type="button"
          disabled={check === "checking"}
          onClick={onVerify}
          className="shrink-0 rounded bg-neutral-700 px-2 py-1"
        >
          Verify
        </button>
        <div role="status" data-testid="log-check">
          <Check check={check} rows={rows} />
        </div>
      </footer>
    </section>
  );
}

function Row({
  row,
  onUndo,
}: {
  row: LogRow;
  onUndo: (actionId: string) => void;
}): JSX.Element {
  const name = `${row.pluginId}.${row.tool}`;
  const args = argsText(row.args);
  return (
    <li data-testid="action" className="flex flex-col gap-0.5 text-sm">
      <div className="flex items-start justify-between gap-3">
        <span className="font-medium">{name}</span>
        <time dateTime={row.createdAt} className="shrink-0 text-xs text-neutral-400">
          {timeText(row.createdAt)}
        </time>
      </div>
      {args === "" ? null : <span className="break-words text-neutral-300">{args}</span>}
      <div className="flex items-center justify-between gap-3 text-xs text-neutral-400">
        <span>
          {[
            OUTCOME_WORDS[row.status],
            row.error?.replaceAll("_", " "),
            `T${String(row.tier)}`,
            row.confirmation === null ? null : CONFIRMATION_WORDS[row.confirmation],
            row.undoes === null ? null : "took back an earlier action",
          ]
            .filter(Boolean)
            .join(" · ")}
        </span>
        {!row.undoable ? null : (
          <button
            type="button"
            aria-label={`Undo ${name}, ${timeText(row.createdAt)}`}
            onClick={() => {
              onUndo(row.actionId);
            }}
            className="rounded bg-neutral-700 px-2 py-1 text-neutral-100"
          >
            Undo
          </button>
        )}
      </div>
    </li>
  );
}

function Check({
  check,
  rows,
}: {
  check: ActionLogPanelProps["check"];
  rows: LogRow[];
}): JSX.Element | null {
  if (check === null) return null;
  if (check === "checking") return <>Checking…</>;
  if (check.ok) {
    return (
      <span className="text-emerald-300">
        {check.checked === 1
          ? "The one action in the log adds up."
          : `All ${String(check.checked)} actions in the log add up.`}
      </span>
    );
  }

  const [first, ...others] = check.problems;
  const row = rows.find((each) => each.actionId === first?.action_id);
  const where =
    first?.action_id == null
      ? "The log as a whole"
      : row === undefined
        ? `Action ${first.action_id}`
        : `${row.pluginId}.${row.tool}, ${timeText(row.createdAt)}`;
  return (
    <span className="text-red-300">
      This log has been altered. {where}: {first?.problem ?? "it does not add up"}.
      {others.length === 0 ? "" : ` There are ${String(others.length)} more problems.`}
    </span>
  );
}
