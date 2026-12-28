// The confirmation card (F9 §4.4).
//
// This is a Guard surface, not a dialog. These of its rules are not styling:
//
// 1. **The buttons are exactly `accepts`.** A T3 confirmation offers click or
//    typed only, and the shell may not add a voice option. The core refuses a
//    `kind` outside `accepts` as well.
// 2. **The preview is shown as received.** `args_preview` arrives masked and
//    the shell never asks for more. A draft arrives in its own frame (T2.38),
//    because F13 §6 wants the whole of it read, and is shown below the preview:
//    what is being asked about is still the call.
// 3. **Untrusted turns are marked**, because that is the case where the user
//    most needs to know why they are being asked at all.
// 4. **Nobody allows by accident.** The card takes the focus itself, so that an
//    Enter meant for something else does nothing. "Don't allow" comes first. And
//    "Allow" waits half a second, for a click that was already on its way.
//
// Everything here is text. React escapes what it renders, which is what makes
// the safety case -- a summary containing markup or an instruction is shown,
// not obeyed.

import { useEffect, useRef, useState } from "react";

import type {
  ConfirmationKind,
  ConfirmationRequestedPayload,
  DraftReadyPayload,
} from "../ipc/generated";
import { Button } from "../ui/Button";
import { Notice } from "../ui/Notice";
import { assetUrl } from "./asset";

/** Long enough for a click aimed at whatever was there before. */
export const SETTLE_MS = 500;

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

  const [settled, setSettled] = useState(false);
  const card = useRef<HTMLElement>(null);
  useEffect(() => {
    card.current?.focus();
    const timer = setTimeout(() => {
      setSettled(true);
    }, SETTLE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, []);

  // Exactly `accepts`, in the protocol's order, and nothing added.
  const kinds = request.accepts;
  const clickable = kinds.includes("click");
  const typed = kinds.includes("typed");
  const picture = pictureIn(request.args_preview);
  const pictureSrc = picture === null ? null : assetUrl(picture);

  return (
    <section
      ref={card}
      tabIndex={-1}
      aria-label="Scout needs your answer"
      aria-describedby="confirmation-summary"
      className="arrive m-4 flex min-h-40 shrink flex-col rounded-panel border border-asking bg-raised shadow-panel"
    >
      <div className="min-h-0 flex-1 overflow-y-auto p-4">
        <p id="confirmation-summary" data-testid="summary" className="text-title font-semibold break-words">
          {request.summary}
        </p>
        {/* The tool the core will run, from its own fields: the sentence above
            is the plugin's wording, and this line is not. */}
        <p className="mt-1 text-label text-quiet">
          <span data-testid="action">
            {request.plugin_id}.{request.tool}
          </span>
          {/* T0 and T1 are asked about only because of what the turn read (ADR
              0010). "Reads something" is the wrong thing to say about opening an
              address, and the reason below says the right one. */}
          {request.risk_tier >= 2 ? (
            <span data-testid="tier">
              {" "}
              · Risk {String(request.risk_tier)}: {TIER_LABELS[request.risk_tier] ?? "unknown"}
            </span>
          ) : null}
        </p>
        {request.reason !== null ? (
          <p data-testid="reason" className="text-label text-quiet">
            {request.reason}
          </p>
        ) : null}

        <dl data-testid="args-preview" className="mt-3 flex flex-col gap-2 text-label">
          {Object.entries(request.args_preview).map(([name, value]) => (
            <div key={name}>
              <dt className="text-quiet">{name}</dt>
              {/* Shown as received: the core masked it, and the shell does not
                  reformat what it was given. */}
              {name === "preview" ? (
                // What would leave the device, all of it. It scrolls so that a
                // long page does not push the buttons off the panel.
                <dd
                  data-testid="preview"
                  tabIndex={0}
                  className="max-h-48 overflow-y-auto rounded-card border border-hairline p-2 whitespace-pre-wrap break-words"
                >
                  {String(value)}
                </dd>
              ) : (
                <dd className="break-words">{String(value)}</dd>
              )}
            </div>
          ))}
        </dl>

        {picture !== null ? (
          <figure data-testid="picture" className="mt-3 text-label">
            {pictureSrc !== null ? (
              <img
                src={pictureSrc}
                alt="The picture Scout is asking to send"
                className="rounded-card border border-hairline"
              />
            ) : null}
            <figcaption className="mt-1 text-quiet">This picture is what would be sent.</figcaption>
          </figure>
        ) : null}

        {draft !== null ? (
          <section aria-label="The draft in full" className="mt-3">
            {/* Whole and unformatted: F13 §6 asks for the draft, not a summary
                of it, and a draft the user cannot read is one they cannot
                judge. `pre` because the line breaks are the mail's. */}
            <pre
              data-testid="draft"
              tabIndex={0}
              className="max-h-64 overflow-y-auto rounded-card border border-hairline p-3 font-sans text-label whitespace-pre-wrap break-words"
            >
              {draft.text}
            </pre>
            <p data-testid="destination" className="mt-1 text-label text-quiet">
              {draft.destination === "page"
                ? "It will be typed into the page in Scout’s browser window."
                : draft.destination === "window"
                  ? "It will be typed into the window in front."
                  : "It will be put on your clipboard."}
            </p>
          </section>
        ) : null}
      </div>

      {/* Outside what scrolls, so that neither the warning nor the answer can be
          pushed out of sight by how much there is to read. */}
      <div data-testid="answer" className="flex shrink-0 flex-col gap-3 border-t border-hairline p-4">
        {request.untrusted ? (
          <div data-testid="untrusted">
            <Notice>This came from content Scout read, not from you.</Notice>
          </div>
        ) : null}
        {clickable ? (
          <div className="flex flex-wrap items-center gap-2">
            <Button
              data-testid="no"
              onClick={() => {
                onAnswer(false, "click");
              }}
            >
              Don’t allow
            </Button>
            <Button
              kind="primary"
              data-testid="yes"
              disabled={!settled}
              onClick={() => {
                onAnswer(true, "click");
              }}
            >
              Allow
            </Button>
            {kinds.includes("voice") ? (
              <span className="text-label text-quiet">You can also say yes or no.</span>
            ) : null}
          </div>
        ) : null}

        {typed ? (
          <form
            data-testid="typed"
            className="flex flex-wrap items-end gap-2"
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
            <label htmlFor="confirmation" className="flex-1 text-label text-quiet">
              Type yes to confirm
              <input
                id="confirmation"
                name="confirmation"
                autoComplete="off"
                className="quick mt-1 block min-h-8 w-full rounded-card border border-edge bg-bg px-3 text-body text-ink"
              />
            </label>
            <Button type="submit">Confirm</Button>
            {mistyped ? (
              <Notice kind="problem">
                Nothing has run. Type the word yes to confirm, or no to stop.
              </Notice>
            ) : null}
          </form>
        ) : null}
      </div>
    </section>
  );
}
