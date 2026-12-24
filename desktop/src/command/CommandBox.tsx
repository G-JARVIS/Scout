// The Ctrl+Space command box (T1.9, F3).
//
// One line, open over whatever has focus, and the same pipeline as a spoken
// command: the box builds a `command.submit` frame and nothing else. It does
// not route, does not decide, and does not confirm -- F3 §6 is explicit that
// typing is not a confirmation, so a T2 action typed here is confirmed exactly
// as one that was spoken.
//
// The reply is shown in the box while it is open (F3 §4.4), which answers one
// of §12's open questions by doing the thing the spec's own behaviour section
// describes: the box stays open until Escape or the next submission.

import { useEffect, useRef, useState, type JSX, type KeyboardEvent } from "react";

import { MAX_LENGTH, checkSubmission } from "./submit";

export interface CommandBoxProps {
  /** Shown under the box: the last reply, or a clarifying question. */
  message?: string;
  sessionId?: string | null;
  onSubmit: (text: string, sessionId: string | null) => void;
  onClose: () => void;
}

export function CommandBox({
  message = "",
  sessionId = null,
  onSubmit,
  onClose,
}: CommandBoxProps): JSX.Element {
  const [text, setText] = useState("");
  const [problem, setProblem] = useState("");
  const field = useRef<HTMLInputElement>(null);

  useEffect(() => {
    // AC1: open *focused*. A box that opens unfocused makes the user click a
    // window they just summoned with the keyboard.
    field.current?.focus();
  }, []);

  function keyDown(event: KeyboardEvent<HTMLInputElement>): void {
    if (event.key === "Escape") {
      // AC3: closes, and nothing is sent.
      event.preventDefault();
      onClose();
      return;
    }

    if (event.key !== "Enter") return;
    event.preventDefault();

    const checked = checkSubmission(text, sessionId);
    if (!checked.ok) {
      setProblem(checked.reason);
      return;
    }

    setProblem("");
    onSubmit(checked.payload.text, checked.payload.session_id);
    // AC2: sent once, and the box clears. Clearing here rather than waiting
    // for the core means a slow route cannot be submitted twice by someone
    // pressing Enter again.
    setText("");
  }

  const over = text.trim().length > MAX_LENGTH;

  return (
    <section className="scout-command-box" aria-label="Type a command for Scout">
      <input
        ref={field}
        data-testid="command-input"
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          setProblem("");
        }}
        onKeyDown={keyDown}
        aria-invalid={over}
        // No maxLength: the box has to be able to *hold* an over-long paste in
        // order to say how much too long it is (AC5). Truncating a paste
        // silently changes the command instead of refusing it.
        autoComplete="off"
        spellCheck={false}
        placeholder="Tell Scout what to do"
      />
      {problem === "" ? null : (
        <p data-testid="problem" role="alert">
          {problem}
        </p>
      )}
      {message === "" ? null : <p data-testid="reply">{message}</p>}
    </section>
  );
}
