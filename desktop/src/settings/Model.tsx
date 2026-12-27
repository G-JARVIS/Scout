/** Which model answers, where it is, and its key (F18 §4.6). */
import { useState, type JSX } from "react";

import type { ProviderChangedPayload, ProviderSetting } from "../ipc/generated";
import { Button } from "../ui/Button";
import { TextField } from "../ui/Field";
import { Notice } from "../ui/Notice";
import { Card } from "../ui/Surface";
import { Group, Text, TextSetting, Toggle, valueOf, type Settings } from "./controls";

const NAMES: Record<string, string> = {
  gemini: "Google Gemini",
  groq: "Groq",
  openai_compat: "Another service",
  anthropic: "Anthropic",
  ollama: "Ollama, on this laptop",
};

/** The two whose address is the user's to give. */
const HAS_ADDRESS: readonly string[] = ["openai_compat", "ollama"];

export interface ModelProps {
  settings: Settings;
  provider: ProviderChangedPayload | null;
  /** Why the last model or the switch below could not be used. */
  problem: string;
  /** Outside IPC. Both reject with a sentence to show. */
  onStoreKey: (provider: string, key: string) => Promise<void>;
  onRemoveKey: (provider: string) => Promise<void>;
}

export function Model({
  settings,
  provider,
  problem,
  onStoreKey,
  onRemoveKey,
}: ModelProps): JSX.Element {
  const active = valueOf(settings, "provider");
  return (
    <>
      <Group title="Privacy first">
        <Toggle
          settings={settings}
          of="offline"
          label="Keep my words on this laptop"
          help="Uses the model in Ollama and turns speech into text here. Searching the web or opening a site still uses the internet."
        />
        {problem === "" ? null : <Notice kind="problem">{problem}</Notice>}
        {provider?.note == null ? null : <Notice>{provider.note}</Notice>}
      </Group>
      <Group title="Models">
        <p className="text-label text-quiet" data-testid="provider-name">
          In use now: {provider?.name ?? "none"}
        </p>
        <ul className="flex flex-col gap-3">
          {settings.listed.providers
            .filter((each) => each.supported)
            .map((each) => (
              <li key={each.kind}>
                <Provider
                  settings={settings}
                  provider={each}
                  active={each.kind === active}
                  onStoreKey={onStoreKey}
                  onRemoveKey={onRemoveKey}
                />
              </li>
            ))}
        </ul>
      </Group>
      <Group title="Limit">
        <TextSetting
          settings={settings}
          of="daily_token_budget"
          label="Tokens a day, at most"
          help="A token is about four letters. Scout stops asking the model when they are used up."
          inputMode="numeric"
          read={(text) => {
            const plain = text.replace(/[,\s]/g, "");
            // Anything else goes as it is, for the core to refuse with a reason.
            return /^\d+$/.test(plain) ? Number(plain) : text;
          }}
        />
      </Group>
    </>
  );
}

function Provider({
  settings,
  provider,
  active,
  onStoreKey,
  onRemoveKey,
}: {
  settings: Settings;
  provider: ProviderSetting;
  active: boolean;
  onStoreKey: ModelProps["onStoreKey"];
  onRemoveKey: ModelProps["onRemoveKey"];
}): JSX.Element {
  const { kind, model, address, has_key, needs_key } = provider;
  const name = NAMES[kind] ?? kind;
  const of = `provider.${kind}`;
  const [open, setOpen] = useState(active);
  // A model and its address are one change, so a first model waits for its address.
  const [first, setFirst] = useState<string | null>(null);

  const save = (next: { model?: string; address?: string }): void => {
    const wanted = {
      model: next.model ?? model ?? first ?? "",
      address: HAS_ADDRESS.includes(kind) ? (next.address ?? address) : address,
    };
    if (HAS_ADDRESS.includes(kind) && wanted.address === null) {
      setFirst(wanted.model);
      return;
    }
    settings.set(of, wanted);
  };

  return (
    <Card label={name}>
      <div className="flex items-center justify-between gap-3">
        <div>
          <p className="font-semibold">{name}</p>
          <p className="text-label text-quiet" data-testid={`key-${kind}`}>
            {[active ? "In use" : "", needs_key ? (has_key ? "Key stored" : "No key") : "No key needed"]
              .filter((each) => each !== "")
              .join(" · ")}
          </p>
        </div>
        <Button
          kind="quiet"
          aria-expanded={open}
          aria-label={`${open ? "Close" : "Set up"} ${name}`}
          onClick={() => {
            setOpen(!open);
          }}
        >
          {open ? "Close" : "Set up"}
        </Button>
      </div>
      {open ? (
        <div className="mt-3 flex flex-col gap-3">
          {HAS_ADDRESS.includes(kind) ? (
            <Text
              label="Address"
              value={address ?? ""}
              answered={settings.listed}
              inputMode="url"
              onCommit={(text) => {
                save({ address: text });
              }}
            />
          ) : null}
          <Text
            label="Model"
            value={model ?? first ?? ""}
            answered={settings.listed}
            onCommit={(text) => {
              save({ model: text });
            }}
          />
          {settings.refused[of] === undefined ? null : (
            <Notice kind="problem">{settings.refused[of]}</Notice>
          )}
          {needs_key ? (
            <Key name={name} kind={kind} stored={has_key} onStore={onStoreKey} onRemove={onRemoveKey} />
          ) : null}
          {active ? null : (
            <div>
              <Button
                aria-label={`Use ${name}`}
                disabled={needs_key && !has_key}
                onClick={() => {
                  settings.set("provider", kind);
                }}
              >
                Use this one
              </Button>
              {settings.refused["provider"] === undefined ? null : (
                <Notice kind="problem">{settings.refused["provider"]}</Notice>
              )}
            </div>
          )}
        </div>
      ) : null}
    </Card>
  );
}

/** The key is in this component for as long as it takes to hand it over. */
function Key({
  name,
  kind,
  stored,
  onStore,
  onRemove,
}: {
  name: string;
  kind: string;
  stored: boolean;
  onStore: ModelProps["onStoreKey"];
  onRemove: ModelProps["onRemoveKey"];
}): JSX.Element {
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  const run = (work: Promise<void>): void => {
    setBusy(true);
    setProblem("");
    work
      .then(() => {
        setKey("");
      })
      .catch((error: unknown) => {
        setProblem(error instanceof Error ? error.message : String(error));
      })
      .finally(() => {
        setBusy(false);
      });
  };

  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (key.trim() !== "" && !busy) run(onStore(kind, key.trim()));
      }}
    >
      <TextField
        type="password"
        label={stored ? `A new key for ${name}` : `The key for ${name}`}
        help="Kept in Windows Credential Manager. Scout never shows it again."
        {...(problem === "" ? {} : { problem })}
        value={key}
        onChange={(event) => {
          setKey(event.target.value);
        }}
      />
      <div className="flex gap-2">
        <Button type="submit" disabled={busy || key.trim() === ""}>
          Store key
        </Button>
        {stored ? (
          <Button
            kind="quiet"
            disabled={busy}
            aria-label={`Remove the key for ${name}`}
            onClick={() => {
              run(onRemove(kind));
            }}
          >
            Remove key
          </Button>
        ) : null}
      </div>
    </form>
  );
}
