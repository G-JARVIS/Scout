// Controls with a name. `label` is required on every one, so a control that a
// screen reader cannot name does not compile.

import { useId, type InputHTMLAttributes, type JSX, type ReactNode } from "react";

import { Notice } from "./Notice";

const BOX =
  "quick min-h-8 w-full rounded-card border border-edge bg-raised px-3 py-1 text-body text-ink " +
  "placeholder:text-quiet hover:border-ink disabled:opacity-50";

interface Named {
  label: string;
  /** What it does, in a sentence, where the name is not enough. */
  help?: string;
  /** Why the last thing entered was not accepted. */
  problem?: string;
}

interface Described {
  id: string;
  "aria-describedby"?: string;
  "aria-invalid"?: true;
}

function Labelled({
  label,
  help,
  problem,
  children,
}: Named & { children: (control: Described) => ReactNode }): JSX.Element {
  const id = useId();
  const said = [
    help === undefined ? null : `${id}-help`,
    problem === undefined ? null : `${id}-problem`,
  ].filter((each) => each !== null);
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-body">
        {label}
      </label>
      {help === undefined ? null : (
        <p id={`${id}-help`} className="text-label text-quiet">
          {help}
        </p>
      )}
      {children({
        id,
        ...(said.length === 0 ? {} : { "aria-describedby": said.join(" ") }),
        ...(problem === undefined ? {} : { "aria-invalid": true }),
      })}
      {problem === undefined ? null : (
        <div id={`${id}-problem`}>
          <Notice kind="problem">{problem}</Notice>
        </div>
      )}
    </div>
  );
}

export type TextFieldProps = Named &
  Omit<InputHTMLAttributes<HTMLInputElement>, "className" | "id">;

export function TextField({ label, help, problem, ...rest }: TextFieldProps): JSX.Element {
  return (
    <Labelled
      label={label}
      {...(help === undefined ? {} : { help })}
      {...(problem === undefined ? {} : { problem })}
    >
      {(control) => <input className={BOX} autoComplete="off" {...rest} {...control} />}
    </Labelled>
  );
}

export interface SelectFieldProps<Value extends string> extends Named {
  value: Value;
  options: readonly { value: Value; label: string }[];
  disabled?: boolean;
  onChange: (value: Value) => void;
}

/** Windows' own list: it is already right for the keyboard and a screen reader. */
export function SelectField<Value extends string>({
  label,
  help,
  problem,
  value,
  options,
  disabled = false,
  onChange,
}: SelectFieldProps<Value>): JSX.Element {
  return (
    <Labelled
      label={label}
      {...(help === undefined ? {} : { help })}
      {...(problem === undefined ? {} : { problem })}
    >
      {(control) => (
        <select
          className={BOX}
          value={value}
          disabled={disabled}
          onChange={(event) => {
            // Looked up rather than cast: only a value that was offered goes on.
            const chosen = options.find((option) => option.value === event.target.value);
            if (chosen !== undefined) onChange(chosen.value);
          }}
          {...control}
        >
          {options.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      )}
    </Labelled>
  );
}

export interface SwitchProps extends Omit<Named, "problem"> {
  on: boolean;
  disabled?: boolean;
  onChange: (on: boolean) => void;
}

/**
 * On or off, at once.
 *
 * On is the knob's place and a filled track, not a colour: the accent is for
 * primary actions, and a colour alone would not be a sign for everybody.
 */
export function Switch({
  label,
  help,
  on,
  disabled = false,
  onChange,
}: SwitchProps): JSX.Element {
  const id = useId();
  return (
    <div className="flex items-center justify-between gap-4">
      <div>
        <span id={id} className="text-body">
          {label}
        </span>
        {help === undefined ? null : (
          <p id={`${id}-help`} className="text-label text-quiet">
            {help}
          </p>
        )}
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={on}
        aria-labelledby={id}
        aria-describedby={help === undefined ? undefined : `${id}-help`}
        disabled={disabled}
        onClick={() => {
          onChange(!on);
        }}
        className={`quick flex h-8 w-14 shrink-0 items-center rounded-full border px-1 disabled:opacity-50 ${
          on ? "border-ink bg-ink" : "border-edge bg-raised"
        }`}
      >
        <span
          aria-hidden="true"
          className={`quick size-5 rounded-full border border-transparent ${
            on ? "translate-x-6 bg-bg" : "bg-edge"
          }`}
        />
      </button>
    </div>
  );
}
