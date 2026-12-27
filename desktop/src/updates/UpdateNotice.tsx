/**
 * The notice that there is a new version (T3.18).
 *
 * It waits to be asked. "Later" puts it away until Scout starts again or a newer
 * version comes. Below the oldest supported version it stays, and Scout goes on
 * working all the same.
 */
import { useCallback, useEffect, useState, type JSX } from "react";

import type { UpdateStatus, Updates } from "./updates";

export function UpdateNotice({ updates }: { updates: Updates }): JSX.Element | null {
  const [status, setStatus] = useState<UpdateStatus | null>(null);
  const [putOff, setPutOff] = useState<string | null>(null);
  const [installing, setInstalling] = useState(false);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    let gone = false;
    const look = (): void => {
      updates.status().then(
        (next) => {
          if (!gone) setStatus(next);
        },
        () => undefined,
      );
    };
    look();
    const stop = updates.onChange(look);
    return () => {
      gone = true;
      stop();
    };
  }, [updates]);

  const install = useCallback(
    async (version: string): Promise<void> => {
      setInstalling(true);
      setProblem("");
      try {
        await updates.install(version);
      } catch (reason) {
        setProblem(reason instanceof Error ? reason.message : String(reason));
      } finally {
        setInstalling(false);
      }
    },
    [updates],
  );

  if (status === null) return null;
  const { version, tooOld } = status;
  if (!tooOld && (version === null || version === putOff)) return null;

  return (
    <section
      role="status"
      aria-label="Update"
      data-testid="update"
      className="arrive rounded-card border border-hairline bg-raised p-3 text-label"
    >
      {!tooOld ? null : (
        <p>
          Scout {status.current} is no longer supported.
          {version === null ? " It still works. A newer version will be offered here." : ""}
        </p>
      )}
      {version === null ? null : (
        <>
          <p>Scout {version} is ready to install.</p>
          {status.notes === null || status.notes === "" ? null : (
            <p className="mt-1 max-h-32 overflow-y-auto text-label whitespace-pre-line text-quiet">
              {status.notes}
            </p>
          )}
          <div className="mt-2 flex flex-wrap items-center gap-2 text-label">
            <button
              type="button"
              disabled={installing}
              className="rounded-card accent px-3 py-1 disabled:opacity-60"
              onClick={() => {
                void install(version);
              }}
            >
              {installing ? "Downloading…" : "Install and restart"}
            </button>
            {tooOld || installing ? null : (
              <button
                type="button"
                className="rounded-card border border-edge bg-raised px-3 py-1"
                onClick={() => {
                  setPutOff(version);
                }}
              >
                Later
              </button>
            )}
          </div>
        </>
      )}
      {problem === "" ? null : (
        <p role="alert" className="mt-2 text-label text-ink">
          {problem}
        </p>
      )}
    </section>
  );
}
