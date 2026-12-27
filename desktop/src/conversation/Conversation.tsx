/**
 * The conversation: what was said, what Scout answered, and what it did (F9, F3 §4.4).
 *
 * Everything in it is text. A reply or an argument may hold words from a web page, and
 * they are shown and never obeyed.
 */
import { useEffect, useRef, type JSX } from "react";

import { argsText } from "../actions/log";
import { Button } from "../ui/Button";
import { Notice } from "../ui/Notice";
import { outcomeWords, toolWords, type Entry } from "./entries";

export interface ConversationProps {
  entries: Entry[];
  /** What has been heard so far, while the user is still speaking. */
  partial: string;
  /** What to say before anything has been said. */
  empty: string;
  onUndo: (actionId: string) => void;
}

export function Conversation({ entries, partial, empty, onUndo }: ConversationProps): JSX.Element {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // Not there in a test's window, which has no layout.
    (end.current as Partial<HTMLDivElement> | null)?.scrollIntoView?.({ block: "end" });
  }, [entries.length, partial]);

  return (
    <div
      role="log"
      aria-label="Conversation"
      tabIndex={0}
      data-testid="conversation"
      className="relative flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 py-4"
    >
      {entries.length === 0 && partial === "" ? (
        <p className="m-auto max-w-72 text-center text-quiet">{empty}</p>
      ) : null}
      {entries.map((entry) => (
        <Line key={entry.id} entry={entry} onUndo={onUndo} />
      ))}
      {partial === "" ? null : (
        <p data-testid="caption" className="self-end text-right text-quiet">
          {partial}
        </p>
      )}
      <div ref={end} />
    </div>
  );
}

function Line({
  entry,
  onUndo,
}: {
  entry: Entry;
  onUndo: ConversationProps["onUndo"];
}): JSX.Element {
  if (entry.kind === "problem") return <Notice kind="problem">{entry.text}</Notice>;
  if (entry.kind === "did") return <Did row={entry.row} onUndo={onUndo} />;
  const yours = entry.kind === "you";
  return (
    <p
      data-testid={yours ? "you" : "reply"}
      className={`max-w-[85%] break-words whitespace-pre-wrap ${
        yours ? "self-end rounded-card border border-hairline bg-raised px-3 py-2" : "self-start"
      }`}
    >
      <span className="sr-only">{yours ? "You: " : "Scout: "}</span>
      {entry.text}
    </p>
  );
}

function Did({
  row,
  onUndo,
}: {
  row: Extract<Entry, { kind: "did" }>["row"];
  onUndo: ConversationProps["onUndo"];
}): JSX.Element {
  const args = argsText(row.args);
  const name = toolWords(row.tool);
  return (
    <div
      data-testid="did"
      data-status={row.status}
      className="flex items-start justify-between gap-3 border-l border-edge pl-3 text-label"
    >
      <div className="min-w-0">
        <p>
          {name} <span className="text-quiet">· {outcomeWords(row)}</span>
        </p>
        {args === "" ? null : (
          <p className="line-clamp-2 break-words text-quiet" title={args}>
            {args}
          </p>
        )}
      </div>
      {!row.undoable ? null : (
        <Button
          kind="quiet"
          aria-label={`Undo: ${name}`}
          onClick={() => {
            onUndo(row.actionId);
          }}
        >
          Undo
        </Button>
      )}
    </div>
  );
}
