/**
 * Controls that show what the core last said, and not what was clicked (F18 §4.3).
 *
 * There is no Save button. A change goes to the core at once, the control moves when
 * the core has written it, and stays where it was, with the reason, when it has not.
 */
import { useEffect, useRef, useState, type JSX, type ReactNode } from "react";

import type { SettingsListedPayload } from "../ipc/generated";
import { Button } from "../ui/Button";
import { SelectField, Switch, TextField } from "../ui/Field";
import { Notice } from "../ui/Notice";
import { Card } from "../ui/Surface";

/** What every section is given. */
export interface Settings {
  listed: SettingsListedPayload;
  refused: Record<string, string>;
  set: (key: string, value: unknown) => void;
}

export function valueOf({ listed }: Settings, key: string): unknown {
  return listed.settings.find((row) => row.key === key)?.value;
}

/** The core says which settings wait for the next start. The shell never guesses. */
function helped({ listed }: Settings, key: string, help?: string): { help?: string } {
  const later = listed.settings.find((row) => row.key === key)?.applies === "next_start";
  const said = [help, later ? "Applies from the next start." : undefined].filter(
    (each) => each !== undefined,
  );
  return said.length === 0 ? {} : { help: said.join(" ") };
}

interface Common {
  settings: Settings;
  /** The setting's name in the protocol. */
  of: string;
  label: string;
  help?: string;
}

export function Toggle({
  settings,
  of,
  label,
  help,
  onChange,
}: Common & {
  /** Instead of changing it at once: for a switch that has something to say first. */
  onChange?: (on: boolean) => void;
}): JSX.Element {
  const problem = settings.refused[of];
  return (
    <div>
      <Switch
        label={label}
        {...helped(settings, of, help)}
        on={valueOf(settings, of) === true}
        onChange={
          onChange ??
          ((on) => {
            settings.set(of, on);
          })
        }
      />
      {problem === undefined ? null : <Notice kind="problem">{problem}</Notice>}
    </div>
  );
}

export interface Option {
  value: unknown;
  label: string;
}

/** A list of values of any kind: a number, or null for "for good". */
export function Choice({
  settings,
  of,
  label,
  help,
  options,
  other = String,
  onChange,
}: Common & {
  options: readonly Option[];
  /** Names a value that is set but not offered, as one written by hand can be. */
  other?: (value: unknown) => string;
  onChange?: (value: unknown) => void;
}): JSX.Element {
  const now = valueOf(settings, of);
  const known = options.some((option) => same(option.value, now));
  const all = known ? options : [{ value: now, label: other(now) }, ...options];
  const problem = settings.refused[of];
  return (
    <SelectField
      label={label}
      {...helped(settings, of, help)}
      {...(problem === undefined ? {} : { problem })}
      value={coded(now)}
      options={all.map((option) => ({
        value: coded(option.value),
        label: option.label,
      }))}
      onChange={(chosen) => {
        const option = all.find((each) => coded(each.value) === chosen);
        if (option === undefined || same(option.value, now)) return;
        if (onChange === undefined) settings.set(of, option.value);
        else onChange(option.value);
      }}
    />
  );
}

function same(one: unknown, other: unknown): boolean {
  return coded(one) === coded(other);
}

/** A list holds text, so a value is written as JSON. */
function coded(value: unknown): string {
  return JSON.stringify(value ?? null);
}

/**
 * Text that is sent when the user leaves it or presses Enter.
 *
 * What was typed stays until the core has answered. Then what is shown is what is
 * stored: the new value, or the old one with the reason beside it.
 */
export function Text({
  label,
  help,
  value,
  problem,
  /** Changes whenever the core has answered anything. */
  answered,
  onCommit,
  ...rest
}: {
  label: string;
  help?: string;
  value: string;
  problem?: string | undefined;
  answered: unknown;
  onCommit: (text: string) => void;
  inputMode?: "numeric" | "url";
  placeholder?: string;
}): JSX.Element {
  const [draft, setDraft] = useState<string | null>(null);
  const sent = useRef(false);
  useEffect(() => {
    if (sent.current) {
      sent.current = false;
      setDraft(null);
    }
  }, [answered, problem]);

  const commit = (): void => {
    if (draft === null || sent.current) return;
    const text = draft.trim();
    if (text === "" || text === value) {
      setDraft(null);
      return;
    }
    sent.current = true;
    onCommit(text);
  };

  return (
    <TextField
      label={label}
      {...(help === undefined ? {} : { help })}
      {...(problem === undefined ? {} : { problem })}
      {...rest}
      value={draft ?? value}
      onChange={(event) => {
        sent.current = false;
        setDraft(event.target.value);
      }}
      onBlur={commit}
      onKeyDown={(event) => {
        if (event.key === "Enter") commit();
        // Escape takes back what was typed, before it closes anything.
        if (event.key === "Escape" && draft !== null) {
          event.preventDefault();
          setDraft(null);
        }
      }}
    />
  );
}

/** A `Text` for one setting. */
export function TextSetting({
  settings,
  of,
  label,
  help,
  read = (text) => text,
  ...rest
}: Common & {
  /** The value to send for what was typed. */
  read?: (text: string) => unknown;
  inputMode?: "numeric" | "url";
}): JSX.Element {
  const value = valueOf(settings, of);
  return (
    <Text
      label={label}
      {...helped(settings, of, help)}
      value={typeof value === "string" || typeof value === "number" ? String(value) : ""}
      problem={settings.refused[of]}
      answered={settings.listed}
      onCommit={(text) => {
        settings.set(of, read(text));
      }}
      {...rest}
    />
  );
}

/** Says what a change means before it is made, and makes it only on a yes. */
export function First({
  children,
  yes,
  no,
  onYes,
  onNo,
}: {
  children: ReactNode;
  yes: string;
  no: string;
  onYes: () => void;
  onNo: () => void;
}): JSX.Element {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    box.current?.focus();
  }, []);
  return (
    <div
      ref={box}
      tabIndex={-1}
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        onNo();
      }}
    >
      <Card label="Before you change this">
        <div className="mb-3 flex flex-col gap-2 text-body">{children}</div>
        <div className="flex flex-wrap gap-2">
          <Button onClick={onNo}>{no}</Button>
          <Button onClick={onYes}>{yes}</Button>
        </div>
      </Card>
    </div>
  );
}

export function Group({ title, children }: { title: string; children: ReactNode }): JSX.Element {
  return (
    <section aria-label={title} className="flex flex-col gap-4">
      <h3 className="text-body font-semibold">{title}</h3>
      {children}
    </section>
  );
}
