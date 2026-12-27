/**
 * The task panel: what is open, and the two things to do about it (T2.16).
 *
 * `F14-tasks-and-reminders.md` §4.6 -- "completing and cancelling are commands
 * and panel buttons" -- and §5, where the buttons are one `tasks.updated`
 * message each. The panel asks the core and the core decides: the buttons go
 * through the same `tasks` tools the voice route uses, so the Guard sees a
 * click exactly as it sees a spoken "mark the form as done".
 *
 * Done and Cancel are two buttons and not one, because they are two different
 * things to have happened: a cancelled task was never finished, and a list that
 * cannot tell them apart is a list that cannot answer "did I do that?".
 */
import type { JSX } from "react";

import type { TaskRow } from "../ipc/generated";
import { said } from "./when";

export interface TaskPanelProps {
  tasks: TaskRow[];
  onUpdate: (taskId: string, status: "done" | "cancelled") => void;
  onClose: () => void;
}

export function TaskPanel({ tasks, onUpdate, onClose }: TaskPanelProps): JSX.Element {
  return (
    <section
      data-testid="task-panel"
      aria-label="Tasks"
      className="min-h-0 flex-1 overflow-y-auto p-4"
    >
      <header className="mb-2 flex items-center justify-between">
        <h2 className="text-title font-semibold">Tasks</h2>
        <button type="button" aria-label="Close tasks" onClick={onClose} className="text-label">
          Close
        </button>
      </header>

      {tasks.length === 0 ? (
        <p data-testid="no-tasks" className="text-label text-quiet">
          Nothing is open.
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {tasks.map((task) => (
            <li key={task.task_id} className="flex items-center justify-between gap-3 text-label">
              <span className="truncate">
                {task.title}
                {task.remind_at === null ? null : (
                  <time dateTime={task.remind_at} className="ml-2 text-label text-quiet">
                    {said(task.remind_at)}
                  </time>
                )}
              </span>
              <span className="flex shrink-0 gap-2">
                <button
                  type="button"
                  aria-label={`Mark ${task.title} as done`}
                  onClick={() => {
                    onUpdate(task.task_id, "done");
                  }}
                  className="rounded-card border border-edge bg-raised px-2 py-1 text-label"
                >
                  Done
                </button>
                <button
                  type="button"
                  aria-label={`Cancel ${task.title}`}
                  onClick={() => {
                    onUpdate(task.task_id, "cancelled");
                  }}
                  className="rounded-card px-2 py-1 text-label text-quiet"
                >
                  Cancel
                </button>
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
