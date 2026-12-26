// The confirmation panel (F9 §4.4, T1.26).
//
// This is a Guard surface, not a dialog. Three of its rules are not styling:
//
// 1. **The buttons are exactly `accepts`.** A T3 confirmation offers click or
//    typed only, and the shell may not add a voice option. The core refuses a
//    `kind` outside `accepts` as well -- both sides, as the protocol requires.
// 2. **The preview is shown as received.** `args_preview` arrives masked and
//    the shell never asks for more. Since T2.37 that includes every argument
//    a plugin marked sensitive, which is why a draft arrives in its own frame
//    (T2.38): F13 §6 wants the whole draft read before it is delivered, and
//    `***` cannot be read. The draft is shown below the preview, not instead
//    of it -- what the panel is asking about is still the call.
// 3. **Untrusted turns are marked**, because that is the case where the user
//    most needs to know why they are being asked at all.
//
// Everything here is text. React escapes what it renders, which is what makes
// the safety case -- a summary containing markup or an instruction is shown,
// not obeyed.

import { useState } from "react";

import type {
  ConfirmationKind,
  ConfirmationRequestedPayload,
  DraftReadyPayload,
} from "../ipc/generated";
import { assetUrl } from "./asset";

export interface ConfirmationPanelProps {
  request: ConfirmationRequestedPayload;
  /** The whole draft behind this question, when it has one (T2.38). */
  draft?: DraftReadyPayload | null;
  onAnswer: (granted: boolean, kind: ConfirmationKind, typedText?: string) => void;
}

/** Where a picture waiting to be sent lives, if this question is about one. */
function pictureIn(preview: Record<string, unknown>): string | null {
  const path = preview["image"];
  return typeof path === "string" && path !== "" ? path : null;
}

const TIER_LABELS: Record<number, string> = {
  2: "changes something",
  3: "cannot be undone",
  4: "not allowed",
};

export function ConfirmationPanel({
  request,
  draft = null,
  onAnswer,
}: ConfirmationPanelProps): React.JSX.Element {
  const [mistyped, setMistyped] = useState(false);

  // Exactly `accepts`, in the protocol's order, and nothing added.
  const kinds = request.accepts;
  const clickable = kinds.includes("click");
  const typed = kinds.includes("typed");
  const picture = pictureIn(request.args_preview);
  const pictureSrc = picture === null ? null : assetUrl(picture);

  return (
    <section className="scout-confirmation" aria-label="Scout needs your answer">
      <p data-testid="summary">{request.summary}</p>
      {/* The tool the core will run, from its own fields: the sentence above
          is the plugin's wording, and this line is not. */}
      <p data-testid="action">
        {request.plugin_id}.{request.tool}
      </p>

      {/* T0 and T1 are asked about only because of what the turn read (ADR
          0010). "Reads something" is the wrong thing to say about opening an
          address, and the reason below says the right one. */}
      {request.risk_tier >= 2 ? (
        <p data-testid="tier">
          Risk {String(request.risk_tier)}: {TIER_LABELS[request.risk_tier] ?? "unknown"}
        </p>
      ) : null}

      {request.reason !== null ? <p data-testid="reason">{request.reason}</p> : null}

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
            {name === "preview" ? (
              // What would leave the device, all of it. It scrolls so that a
              // long page does not push the buttons off the panel.
              <dd
                data-testid="preview"
                tabIndex={0}
                className="max-h-48 overflow-y-auto whitespace-pre-wrap break-words"
              >
                {String(value)}
              </dd>
            ) : (
              <dd>{String(value)}</dd>
            )}
          </div>
        ))}
      </dl>

      {picture !== null ? (
        <figure data-testid="picture">
          {pictureSrc !== null ? (
            <img src={pictureSrc} alt="The picture Scout is asking to send" />
          ) : null}
          <figcaption>This picture is what would be sent.</figcaption>
        </figure>
      ) : null}

      {draft !== null ? (
        <section aria-label="The draft in full">
          {/* Whole and unformatted: F13 §6 asks for the draft, not a summary
              of it, and a draft the user cannot read is one they cannot
              judge. `pre` because the line breaks are the mail's. */}
          <pre data-testid="draft">{draft.text}</pre>
          <p data-testid="destination">
            {draft.destination === "window"
              ? "It will be typed into the window in front."
              : "It will be put on your clipboard."}
          </p>
        </section>
      ) : null}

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
            const word = text.trim().toLowerCase();
            if (word === "yes" || word === "no") {
              onAnswer(word === "yes", "typed", text);
            } else {
              // The core refuses it as well. Said here so that a slip reads as
              // a slip rather than as a button that did nothing.
              setMistyped(true);
            }
          }}
        >
          <label htmlFor="confirmation">Type yes to confirm</label>
          <input id="confirmation" name="confirmation" autoComplete="off" />
          <button type="submit">Confirm</button>
          {mistyped ? (
            <p role="alert">Nothing has run. Type the word yes to confirm, or no to stop.</p>
          ) : null}
        </form>
      ) : null}
    </section>
  );
}
