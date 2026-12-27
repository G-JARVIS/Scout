/**
 * One next step, offered (F21, T3.13).
 *
 * It costs nothing to ignore: it takes no focus, makes no sound, covers nothing,
 * and goes by itself. The core stops waiting at the same time, so a click that
 * comes too late runs nothing.
 */
import { useEffect, type JSX } from "react";

import type { SuggestionOfferedPayload } from "../ipc/generated";

/** F21 §4.6. */
export const SECONDS = 15;

export interface SuggestionCardProps {
  offer: SuggestionOfferedPayload;
  onAnswer: (accepted: boolean) => void;
  /** Turn suggestions off, which is a no to this one as well. */
  onStop: () => void;
  onGone: () => void;
}

export function SuggestionCard({
  offer,
  onAnswer,
  onStop,
  onGone,
}: SuggestionCardProps): JSX.Element {
  const { suggestion_id } = offer;
  useEffect(() => {
    const timer = setTimeout(onGone, SECONDS * 1000);
    return () => {
      clearTimeout(timer);
    };
  }, [suggestion_id, onGone]);

  return (
    <section
      role="status"
      aria-label="Suggestion"
      data-testid="suggestion"
      className="arrive rounded-card border border-hairline bg-raised p-3 text-label"
    >
      <p>{offer.text}</p>
      <div className="mt-2 flex flex-wrap items-center gap-2 text-label">
        <button
          type="button"
          className="rounded-card accent px-3 py-1"
          onClick={() => {
            onAnswer(true);
          }}
        >
          Yes
        </button>
        <button
          type="button"
          className="rounded-card border border-edge bg-raised px-3 py-1"
          onClick={() => {
            onAnswer(false);
          }}
        >
          No thanks
        </button>
        <button type="button" className="px-1 py-1 text-quiet underline" onClick={onStop}>
          Stop suggesting
        </button>
      </div>
    </section>
  );
}
