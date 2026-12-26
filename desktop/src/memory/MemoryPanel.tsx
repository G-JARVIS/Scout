/**
 * The memory panel: everything Scout remembers, and what to do about it (T2.20).
 *
 * `F15-memory.md` §7 -- "the panel lists every memory with its kind,
 * importance and age, and allows editing, pinning and deleting" -- and §5,
 * where each of those is one `memories.updated` message. §4.5's "forget the
 * last hour" is the button at the bottom.
 *
 * Why this screen matters more than a list usually does: the `memory` plugin
 * refuses to forget anything in a turn that has read the screen, the clipboard
 * or a page, and tells the user "you can still forget it from the memory
 * panel". Until this existed, that sentence pointed at nothing.
 *
 * Deleting asks first. Not because a click is unclear, but because the list is
 * the only place a memory can be seen at all: a row deleted by a mis-click is
 * gone with nothing left to say what it said.
 */
import { useState, type JSX } from "react";

import type { MemoryRow } from "../ipc/generated";
import { age } from "./age";

export interface MemoryPanelProps {
  memories: MemoryRow[];
  /** Minutes behind the "forget the last hour" button, from the core's own default. */
  windowMinutes?: number;
  onEdit: (memoryId: string, content: string) => void;
  onPin: (memoryId: string, pinned: boolean) => void;
  onForget: (memoryId: string) => void;
  onForgetRecent: (minutes: number) => void;
  onClose: () => void;
}

const WINDOW_MINUTES = 60;

export function MemoryPanel({
  memories,
  windowMinutes = WINDOW_MINUTES,
  onEdit,
  onPin,
  onForget,
  onForgetRecent,
  onClose,
}: MemoryPanelProps): JSX.Element {
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [confirming, setConfirming] = useState<string | null>(null);
  const [clearing, setClearing] = useState(false);

  return (
    <section
      data-testid="memory-panel"
      aria-label="Memory"
      className="absolute inset-x-4 bottom-4 max-h-[70vh] overflow-y-auto rounded-xl bg-neutral-900/95 p-4 text-neutral-100 shadow-lg"
    >
      <header className="mb-2 flex items-center justify-between">
        <h2 className="text-sm font-medium">What Scout remembers</h2>
        <button type="button" aria-label="Close memory" onClick={onClose} className="text-xs">
          Close
        </button>
      </header>

      {memories.length === 0 ? (
        <p data-testid="no-memories" className="text-sm text-neutral-400">
          Nothing is remembered yet.
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {memories.map((memory) => (
            <li key={memory.memory_id} className="flex flex-col gap-1 text-sm">
              <div className="flex items-start justify-between gap-3">
                {editing === memory.memory_id ? (
                  <input
                    aria-label={`Edit ${memory.content}`}
                    value={draft}
                    onChange={(event) => {
                      setDraft(event.target.value);
                    }}
                    className="flex-1 rounded bg-neutral-800 px-2 py-1 text-sm"
                  />
                ) : (
                  <span className="flex-1">
                    {memory.pinned ? <span aria-hidden="true">📌 </span> : null}
                    {memory.content}
                  </span>
                )}
                <span className="shrink-0 text-xs text-neutral-400">
                  {memory.kind} · {age(memory.created_at)}
                </span>
              </div>

              <div className="flex gap-2 text-xs">
                {editing === memory.memory_id ? (
                  <>
                    <button
                      type="button"
                      aria-label={`Save ${memory.content}`}
                      onClick={() => {
                        const line = draft.trim();
                        // An empty box is a cancel, not a way to blank a line:
                        // an empty memory is not a memory.
                        if (line !== "" && line !== memory.content) {
                          onEdit(memory.memory_id, line);
                        }
                        setEditing(null);
                      }}
                      className="rounded bg-neutral-700 px-2 py-1"
                    >
                      Save
                    </button>
                    <button
                      type="button"
                      aria-label={`Stop editing ${memory.content}`}
                      onClick={() => {
                        setEditing(null);
                      }}
                      className="px-2 py-1 text-neutral-300"
                    >
                      Cancel
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    aria-label={`Edit ${memory.content}`}
                    onClick={() => {
                      setEditing(memory.memory_id);
                      setDraft(memory.content);
                    }}
                    className="px-2 py-1 text-neutral-300"
                  >
                    Edit
                  </button>
                )}

                <button
                  type="button"
                  aria-label={`${memory.pinned ? "Unpin" : "Pin"} ${memory.content}`}
                  onClick={() => {
                    onPin(memory.memory_id, !memory.pinned);
                  }}
                  className="px-2 py-1 text-neutral-300"
                >
                  {memory.pinned ? "Unpin" : "Pin"}
                </button>

                {confirming === memory.memory_id ? (
                  <>
                    <button
                      type="button"
                      aria-label={`Yes, forget ${memory.content}`}
                      onClick={() => {
                        onForget(memory.memory_id);
                        setConfirming(null);
                      }}
                      className="rounded bg-red-900/70 px-2 py-1"
                    >
                      Forget it
                    </button>
                    <button
                      type="button"
                      aria-label={`Keep ${memory.content}`}
                      onClick={() => {
                        setConfirming(null);
                      }}
                      className="px-2 py-1 text-neutral-300"
                    >
                      Keep
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    aria-label={`Forget ${memory.content}`}
                    onClick={() => {
                      setConfirming(memory.memory_id);
                    }}
                    className="px-2 py-1 text-neutral-300"
                  >
                    Forget
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}

      <footer className="mt-3 border-t border-neutral-800 pt-3 text-xs">
        {clearing ? (
          <span className="flex items-center gap-2">
            <span data-testid="forget-recent-question">
              Forget everything from the last {windowMinutes} minutes?
            </span>
            <button
              type="button"
              aria-label="Yes, forget the last hour"
              onClick={() => {
                onForgetRecent(windowMinutes);
                setClearing(false);
              }}
              className="rounded bg-red-900/70 px-2 py-1"
            >
              Forget them
            </button>
            <button
              type="button"
              aria-label="Keep the last hour"
              onClick={() => {
                setClearing(false);
              }}
              className="px-2 py-1 text-neutral-300"
            >
              Keep them
            </button>
          </span>
        ) : (
          <button
            type="button"
            aria-label="Forget the last hour"
            onClick={() => {
              setClearing(true);
            }}
            className="text-neutral-300"
          >
            Forget the last hour
          </button>
        )}
      </footer>
    </section>
  );
}
