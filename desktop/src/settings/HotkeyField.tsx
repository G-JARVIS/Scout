/** Choosing the push-to-talk key by pressing it. */
import { useEffect, useId, useRef, useState, type JSX } from "react";

import { Button } from "../ui/Button";
import { Notice } from "../ui/Notice";
import { pressed, spoken } from "./hotkeys";

export interface HotkeyFieldProps {
  value: string;
  problem?: string | undefined;
  /** Rejects with a sentence to show, and then the key is the one it was. */
  onChange: (combination: string) => Promise<void>;
}

export function HotkeyField({ value, problem, onChange }: HotkeyFieldProps): JSX.Element {
  const id = useId();
  const [asking, setAsking] = useState(false);
  const [failed, setFailed] = useState("");
  const took = useRef(false);
  useEffect(() => {
    setFailed("");
  }, [value]);
  const said = failed === "" ? problem : failed;

  return (
    <div className="flex flex-col gap-1">
      <span id={id} className="text-body">
        Push-to-talk key
      </span>
      <p id={`${id}-help`} className="text-label text-quiet">
        Hold it while you speak. It works in every app.
      </p>
      <div className="flex items-center justify-between gap-4">
        <span data-testid="hotkey" aria-live="polite">
          {asking ? "Press the new keys, or Esc to stop" : spoken(value)}
        </span>
        <Button
          aria-label={asking ? "Stop choosing a key" : "Change the push-to-talk key"}
          aria-describedby={`${id}-help`}
          onClick={() => {
            setFailed("");
            setAsking(!asking);
          }}
          onBlur={() => {
            setAsking(false);
          }}
          onKeyDown={(event) => {
            if (!asking || event.key === "Tab") return;
            // Neither the button nor the window may act on what is being chosen.
            event.preventDefault();
            took.current = true;
            if (event.key === "Escape") {
              setAsking(false);
              return;
            }
            const combination = pressed(event.nativeEvent);
            if (combination === null) return;
            setAsking(false);
            if (combination === value) return;
            onChange(combination).catch((error: unknown) => {
              setFailed(error instanceof Error ? error.message : String(error));
            });
          }}
          onKeyUp={(event) => {
            // Space presses a button when it is let go of, and this one was an answer.
            if (took.current) event.preventDefault();
            took.current = false;
          }}
        >
          {asking ? "Stop" : "Change"}
        </Button>
      </div>
      {said === undefined || said === "" ? null : <Notice kind="problem">{said}</Notice>}
    </div>
  );
}
