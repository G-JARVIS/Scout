// The confirmation panel (F9 §4.4, T1.26).
//
// This is a Guard surface, not a dialog. Three of its rules are not styling:
//
// 1. **The buttons are exactly `accepts`.** A T3 confirmation offers click or
//    typed only, and the shell may not add a voice option. The core refuses a
//    `kind` outside `accepts` as well -- both sides, as the protocol requires.
// 2. **The preview is shown as received.** `args_preview` arrives masked and
//    the shell never asks for more.
// 3. **Untrusted turns are marked**, because that is the case where the user
//    most needs to know why they are being asked at all.
//
// Everything here is text. React escapes what it renders, which is what makes
// the safety case -- a summary containing markup or an instruction is shown,
// not obeyed.

import type { ConfirmationKind, ConfirmationRequestedPayload } from "../ipc/generated";

export interface ConfirmationPanelProps {
  request: ConfirmationRequestedPayload;
  onAnswer: (granted: boolean, kind: ConfirmationKind, typedText?: string) => void;
}

const TIER_LABELS: Record<number, string> = {
  0: "reads something",
  1: "can be undone",
  2: "changes something",
  3: "cannot be undone",
  4: "not allowed",
};

export function ConfirmationPanel({
  request,
  onAnswer,
}: ConfirmationPanelProps): React.JSX.Element {
  // Exactly `accepts`, in the protocol's order, and nothing added.
  const kinds = request.accepts;
  const clickable = kinds.includes("click");
  const typed = kinds.includes("typed");

  return (
    <section className="scout-confirmation" aria-label="Scout needs your answer">
      <p data-testid="summary">{request.summary}</p>

      <p data-testid="tier">
        Risk {String(request.risk_tier)}: {TIER_LABELS[request.risk_tier] ?? "unknown"}
      </p>

      {request.untrusted ? (
        <p data-testid="untrusted" role="note">
          This came from content Scout read, not from you.
        </p>
      ) : null}

      <dl data-testid="args-preview">
        {Object.entries(request.args_preview).map(([name, value]) => (
          <div key={name}>
            <dt>{name}</dt>
            {/* Shown as received: the core masked it, and the shell does not
                reformat what it was given. */}
            <dd>{String(value)}</dd>
          </div>
        ))}
      </dl>

      {clickable ? (
        <div>
          <button
            type="button"
            data-testid="yes"
            onClick={() => {
              onAnswer(true, "click");
            }}
          >
            Yes
          </button>
          <button
            type="button"
            data-testid="no"
            onClick={() => {
              onAnswer(false, "click");
            }}
          >
            No
          </button>
        </div>
      ) : null}

      {typed ? (
        <form
          data-testid="typed"
          onSubmit={(event) => {
            event.preventDefault();
            const field = event.currentTarget.elements.namedItem("confirmation");
            const text = field instanceof HTMLInputElement ? field.value : "";
            onAnswer(true, "typed", text);
          }}
        >
          <label htmlFor="confirmation">Type yes to confirm</label>
          <input id="confirmation" name="confirmation" autoComplete="off" />
          <button type="submit">Confirm</button>
        </form>
      ) : null}
    </section>
  );
}
