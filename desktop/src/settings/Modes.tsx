// The mode editor (F11 §6). The core decides what may be saved: this offers only
// what it listed, and shows its reason when it refuses.

import { useEffect, useRef, useState, type JSX } from "react";

import type { ModeDetail, ModesListedPayload, ModesSavedPayload, ModeTool } from "../ipc/generated";
import { Button } from "../ui/Button";
import { SelectField, Switch, TextField } from "../ui/Field";
import { Notice } from "../ui/Notice";
import { Card } from "../ui/Surface";

export interface ModesProps {
  /** Null until the core has listed them. */
  modes: ModesListedPayload | null;
  /** Why the last save was refused, naming the step. */
  problem: string | undefined;
  onSaveMode: (mode: ModesSavedPayload) => void;
  onDeleteMode: (id: string) => void;
}

type Args = Record<string, unknown>;

interface Step {
  kind: "tool" | "timer";
  plugin?: string;
  tool?: string;
  arguments?: Args;
  minutes?: number | string;
  label?: string;
  optional?: boolean;
}

interface Draft {
  id: string | null;
  name: string;
  phrases: string;
  steps: Step[];
  allowOnly: boolean;
}

const TIMER = "timer";

interface Param {
  type?: string;
  enum?: unknown[];
  required?: boolean;
}

const named = (step: Step): string =>
  step.kind === "timer" ? TIMER : `${step.plugin ?? ""}.${step.tool ?? ""}`;

const words = (name: string): string => name.replace(/_/g, " ");

function fresh(mode: ModeDetail | null): Draft {
  return mode === null
    ? { id: null, name: "", phrases: "", steps: [], allowOnly: false }
    : {
        id: mode.id,
        name: mode.name,
        phrases: mode.phrases.join(", "),
        steps: mode.steps as unknown as Step[],
        allowOnly: mode.allow_only,
      };
}

export function Modes({ modes, problem, onSaveMode, onDeleteMode }: ModesProps): JSX.Element {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [doomed, setDoomed] = useState<string | null>(null);
  const [sent, setSent] = useState(false);
  const before = useRef(modes);

  // A new list after a save means it was taken.
  useEffect(() => {
    if (before.current !== modes && sent) {
      setDraft(null);
      setSent(false);
    }
    before.current = modes;
  }, [modes, sent]);

  if (modes === null) return <p className="text-quiet">Waiting for the list of modes.</p>;

  const edit = (mode: ModeDetail | null): void => {
    setSent(false);
    setDraft(fresh(mode));
  };

  if (draft === null) {
    return (
      <div className="flex flex-col items-start gap-4">
        <p className="text-quiet">Several things Scout does when you say one phrase.</p>
        {modes.modes.map((mode) => (
          <Card key={mode.id} label={mode.name}>
            <p className="text-body font-semibold">{mode.name}</p>
            <p className="text-label text-quiet">Say: {mode.phrases.join(", ")}</p>
            <div className="mt-2 flex flex-wrap gap-2">
              <Button
                aria-label={`Change ${mode.name}`}
                onClick={() => {
                  edit(mode);
                }}
              >
                Change
              </Button>
              {doomed === mode.id ? (
                <Button
                  onClick={() => {
                    setDoomed(null);
                    onDeleteMode(mode.id);
                  }}
                >
                  Delete {mode.name} for good
                </Button>
              ) : (
                <Button
                  kind="quiet"
                  aria-label={`Delete ${mode.name}`}
                  onClick={() => {
                    setDoomed(mode.id);
                  }}
                >
                  Delete
                </Button>
              )}
            </div>
          </Card>
        ))}
        <Button
          kind="primary"
          onClick={() => {
            edit(null);
          }}
        >
          New mode
        </Button>
      </div>
    );
  }

  const change = (part: Partial<Draft>): void => {
    setDraft({ ...draft, ...part });
  };
  const setStep = (at: number, step: Step): void => {
    change({ steps: draft.steps.map((each, index) => (index === at ? step : each)) });
  };
  const chosen = (value: string): Step => {
    if (value === TIMER) return { kind: "timer", minutes: 25 };
    const [plugin, tool] = value.split(".");
    return { kind: "tool", plugin: plugin ?? "", tool: tool ?? "", arguments: {} };
  };
  const choices = [
    ...modes.tools.map((each) => ({
      value: `${each.plugin}.${each.tool}`,
      label: `${words(each.tool)} (${each.plugin})`,
    })),
    { value: TIMER, label: "start a timer" },
  ];

  return (
    <form
      aria-label="Mode"
      className="flex flex-col items-start gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        setSent(true);
        onSaveMode({
          id: draft.id,
          name: draft.name,
          phrases: draft.phrases.split(","),
          steps: draft.steps.map((step) =>
            step.kind === "timer" ? { ...step, minutes: Number(step.minutes) } : { ...step },
          ),
          allow_only: draft.allowOnly,
        });
      }}
    >
      <TextField
        label="Name"
        value={draft.name}
        onChange={(event) => {
          change({ name: event.target.value });
        }}
      />
      <TextField
        label="Say this to start it"
        help="More than one way can be given, with commas between."
        value={draft.phrases}
        onChange={(event) => {
          change({ phrases: event.target.value });
        }}
      />
      {draft.steps.map((step, at) => {
        const number = `Step ${String(at + 1)}`;
        const tool = modes.tools.find((each) => `${each.plugin}.${each.tool}` === named(step));
        const known = choices.some((each) => each.value === named(step));
        return (
          <Card key={at} label={number}>
            <div className="flex flex-col items-start gap-3">
              <SelectField<string>
                label={`${number} does`}
                value={named(step)}
                options={
                  known ? choices : [...choices, { value: named(step), label: named(step) }]
                }
                onChange={(value) => {
                  setStep(at, chosen(value));
                }}
              />
              {step.kind === "timer" ? (
                <TextField
                  label={`${number} minutes`}
                  inputMode="numeric"
                  value={String(step.minutes ?? "")}
                  onChange={(event) => {
                    setStep(at, { ...step, minutes: event.target.value });
                  }}
                />
              ) : (
                <Arguments
                  number={number}
                  tool={tool}
                  given={step.arguments ?? {}}
                  onChange={(args) => {
                    setStep(at, { ...step, arguments: args });
                  }}
                />
              )}
              <Switch
                label={`${number} may fail`}
                on={step.optional ?? false}
                onChange={(optional) => {
                  setStep(at, { ...step, optional });
                }}
              />
              <Button
                kind="quiet"
                onClick={() => {
                  change({ steps: draft.steps.filter((_, index) => index !== at) });
                }}
              >
                Remove {number.toLowerCase()}
              </Button>
            </div>
          </Card>
        );
      })}
      <Button
        onClick={() => {
          change({ steps: [...draft.steps, chosen(choices[0]?.value ?? TIMER)] });
        }}
      >
        Add a step
      </Button>
      <Switch
        label="Allow only what this mode lists"
        help="While it is on, Scout refuses everything else."
        on={draft.allowOnly}
        onChange={(allowOnly) => {
          change({ allowOnly });
        }}
      />
      {sent && problem !== undefined ? <Notice kind="problem">{problem}</Notice> : null}
      <div className="flex gap-2">
        <Button kind="primary" type="submit">
          Save
        </Button>
        <Button
          onClick={() => {
            setDraft(null);
          }}
        >
          Cancel
        </Button>
      </div>
    </form>
  );
}

/** One field for each thing the tool declares it needs. */
function Arguments({
  number,
  tool,
  given,
  onChange,
}: {
  number: string;
  tool: ModeTool | undefined;
  given: Args;
  onChange: (args: Args) => void;
}): JSX.Element {
  const set = (name: string, value: unknown): void => {
    // Left empty, it is not sent: the tool's own default applies.
    const rest = Object.entries(given).filter(([key]) => key !== name);
    onChange(Object.fromEntries(value === "" ? rest : [...rest, [name, value]]));
  };
  return (
    <>
      {Object.entries((tool?.params ?? {}) as Record<string, Param>).map(([name, param]) => {
        const label = `${number} ${words(name)}`;
        const value = String((given[name] as string | number | boolean | undefined) ?? "");
        const options = param.type === "boolean" ? [true, false] : param.enum;
        return options === undefined ? (
          <TextField
            key={name}
            label={label}
            value={value}
            onChange={(event) => {
              const text = event.target.value;
              const number = Number(text);
              const numeric = param.type === "integer" || param.type === "number";
              // What is not a number goes as it was typed, and the core refuses it.
              set(name, numeric && text.trim() !== "" && !Number.isNaN(number) ? number : text);
            }}
          />
        ) : (
          <SelectField<string>
            key={name}
            label={label}
            value={value}
            options={[
              { value: "", label: "Not set" },
              ...options.map((each) => ({ value: String(each), label: String(each) })),
            ]}
            onChange={(picked) => {
              set(name, options.find((each) => String(each) === picked) ?? "");
            }}
          />
        );
      })}
    </>
  );
}
