/**
 * What is waiting, shown once when Scout starts (F16, T2.21).
 *
 * Presentational, like everything in `desktop/src`: the lines arrive composed
 * from the core, because they are the user's own tasks and the shell has no
 * database. The banner's one job beyond showing them is to be easy to get rid
 * of -- §4.5, "a briefing that cannot be interrupted is an obstacle" -- so
 * anything the user does to it dismisses it.
 */
import { useEffect, type JSX } from "react";

import type { BriefingLine } from "../ipc/generated";

export interface BriefingBannerProps {
  /** The lines, in the order the core composed them. */
  lines: BriefingLine[];
  /** Dismiss: stops the speech in the core and takes the banner away. */
  onDismiss: () => void;
}

export function BriefingBanner({ lines, onDismiss }: BriefingBannerProps): JSX.Element | null {
  const showing = lines.length > 0;

  useEffect(() => {
    // AC5: "any key, click or command stops the speech at once". Listening on
    // the window rather than on the banner, because the user reaching for the
    // keyboard is not aiming at it -- and only while there is a briefing up, so
    // a shell with no banner does not answer every keystroke in the app.
    if (!showing) return;
    const dismiss = (): void => {
      onDismiss();
    };
    window.addEventListener("keydown", dismiss);
    return () => {
      window.removeEventListener("keydown", dismiss);
    };
  }, [onDismiss, showing]);

  if (!showing) return null;

  return (
    <section
      data-testid="briefing"
      aria-label="Startup briefing"
      className="pointer-events-auto absolute inset-x-4 top-4 rounded-xl bg-slate-900/90 p-4 text-slate-100 shadow-lg"
    >
      <ul className="space-y-1">
        {lines.map((line) => (
          <li key={`${line.kind}:${line.text}`} data-kind={line.kind} className="text-sm">
            {line.text}
          </li>
        ))}
      </ul>
      <button
        type="button"
        onClick={onDismiss}
        className="mt-3 rounded-md bg-slate-700 px-3 py-1 text-xs hover:bg-slate-600"
      >
        Dismiss
      </button>
    </section>
  );
}
