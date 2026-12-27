/**
 * The command box, at the foot of Scout's window (F3).
 *
 * One line and the same pipeline as a spoken command: it builds a `command.submit`
 * and nothing else. Typing is not a confirmation (F3 §6), so while Scout is asking,
 * what is typed here stays here.
 */
import { useEffect, useRef, useState, type JSX, type KeyboardEvent } from "react";

import { MAX_LENGTH, checkSubmission } from "./submit";

export interface CommandBoxProps {
  /** Changes when the box is asked for, and it then takes the focus. */
  asked?: number;
  /** Why nothing can be sent now, or empty. What was typed is kept. */
  waiting?: string;
  sessionId?: string | null;
  onSubmit: (text: string, sessionId: string | null) => void;
  /** Escape. */
  onClose: () => void;
}

export function CommandBox({
  asked = 0,
  waiting = "",
  sessionId = null,
  onSubmit,
  onClose,
}: CommandBoxProps): JSX.Element {
  const [text, setText] = useState("");
  const [problem, setProblem] = useState("");
  const field = useRef<HTMLInputElement>(null);
  const free = waiting === "";

  useEffect(() => {
    // AC1: open *focused*. A box that opens unfocused makes the user click a
    // window they just summoned with the keyboard. A question has the focus
    // while it is open, and gives it back here.
    if (free) field.current?.focus();
    setProblem("");
  }, [asked, free]);

  function keyDown(event: KeyboardEvent<HTMLInputElement>): void {
    if (event.key === "Escape") {
      // AC3: nothing is sent.
      event.preventDefault();
      onClose();
      return;
    }

    if (event.key !== "Enter") return;
    event.preventDefault();

    const checked = checkSubmission(text, sessionId);
    if (!checked.ok || !free) {
      setProblem(checked.ok ? waiting : checked.reason);
      return;
    }

    setProblem("");
    onSubmit(checked.payload.text, checked.payload.session_id);
    // AC2: sent once, and the box clears. Clearing here rather than waiting
    // for the core means a slow route cannot be submitted twice by someone
    // pressing Enter again.
    setText("");
  }

  return (
    <section aria-label="Type a command for Scout" className="mt-auto shrink-0 border-t border-hairline p-4">
      <input
        ref={field}
        data-testid="command-input"
        aria-label="Tell Scout what to do"
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          setProblem("");
        }}
        onKeyDown={keyDown}
        aria-invalid={text.trim().length > MAX_LENGTH}
        // No maxLength: the box has to be able to *hold* an over-long paste in
        // order to say how much too long it is (AC5). Truncating a paste
        // silently changes the command instead of refusing it.
        autoComplete="off"
        spellCheck={false}
        placeholder="Tell Scout what to do"
        className="quick min-h-10 w-full rounded-card border border-edge bg-raised px-3 text-body placeholder:text-quiet hover:border-ink"
      />
      {problem === "" ? null : (
        <p data-testid="problem" role="alert" className="mt-2 text-label">
          {problem}
        </p>
      )}
    </section>
  );
}
