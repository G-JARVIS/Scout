// First-run setup (07-quality.md §12, T2.41).
//
// Seven steps, under ten minutes, on a laptop where nothing is set up yet. Four
// rules shape this file, and none of them is styling:
//
// 1. **The core decides what is outstanding.** `setup.status` carries
//    `remaining`, and the wizard walks it. The shell never works out for
//    itself whether a key exists or a model is installed -- it cannot see
//    Credential Manager or the models folder, and a wizard that guessed would
//    either ask twice or skip a step.
// 2. **The key never goes over IPC.** Step 4 calls a Tauri command that runs
//    `scout keys set --stdin`; §8 of the protocol says a secret is never sent
//    in a frame, and this file is where that rule would be broken if anywhere.
//    The key is held in a field, sent, and cleared.
// 3. **Nothing is skipped quietly.** A step that fails says so and stays put.
//    The one thing worse than a ten-minute setup is a five-minute setup that
//    leaves Scout unable to answer.
// 4. **The wizard asks, the core acts.** Every answer is a frame or a command;
//    there is nothing in here that touches the machine.
import { useCallback, useEffect, useRef, useState, type JSX } from "react";

import type { SetupStatusPayload } from "../ipc/generated";
import {
  LABELS,
  ORDER,
  answerable,
  firstStep,
  isOutstanding,
  next,
  type SetupStep,
} from "./steps";

/** The providers a user can paste a key for, with where to get one. */
const PROVIDERS = [
  { id: "gemini", name: "Google Gemini", free: "https://aistudio.google.com/apikey" },
  { id: "groq", name: "Groq", free: "https://console.groq.com/keys" },
] as const;

/** The one the wizard offers first. */
const FIRST_PROVIDER = PROVIDERS[0].id;

/** The command the last step offers, which needs nothing set up but Scout. */
const DEMO = "what is on today";

const LANGUAGES = [
  { id: "en-IN", name: "English" },
  { id: "hi-IN", name: "Hindi" },
  { id: "hinglish", name: "Hinglish" },
] as const;

export interface SetupWizardProps {
  /** What the core says is still missing. */
  status: SetupStatusPayload;
  /** The download in flight, as a fraction of the whole run, or null. */
  downloading: number | null;
  /** What the last download run reported, if it failed. */
  problem: string | null;
  /** Why Scout could not go offline, in the core's words, or "". */
  offlineProblem: string;
  /** Write one setting. */
  onSetting: (key: string, value: unknown) => void;
  /** Store a provider key, outside IPC. Rejects with a message to show. */
  onKey: (provider: string, key: string) => Promise<void>;
  /** Ask the core to look again, after something it cannot see changed. */
  onRefresh: () => void;
  /** Start the model download. */
  onModels: () => void;
  /** Run the demo command. */
  onDemo: (text: string) => void;
  /** Say the wizard is finished. */
  onDone: () => void;
}

export function SetupWizard({
  status,
  downloading,
  problem,
  offlineProblem,
  onSetting,
  onKey,
  onRefresh,
  onModels,
  onDemo,
  onDone,
}: SetupWizardProps): JSX.Element {
  const [step, setStep] = useState<SetupStep>(() => firstStep(status));
  const [name, setName] = useState(status.display_name);
  const [key, setKey] = useState("");
  const [provider, setProvider] = useState<string>(FIRST_PROVIDER);
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const asked = useRef(false);

  // Step 5 starts itself. A user who has just chosen a provider should not have
  // to press "download" as well: there is nothing to decide, and the 215 MB
  // take longer than the rest of setup put together.
  useEffect(() => {
    if (step === "models" && status.models_missing.length > 0 && !asked.current) {
      asked.current = true;
      onModels();
    }
  }, [step, status.models_missing.length, onModels]);

  // When the core says a step is finished, move on. Driven by the status rather
  // than by the click that caused it: the click only asks, and the step is done
  // when the core says it is. Only for the screens the core can see -- the
  // hotkey, the privacy screen and the demo are finished by the user clicking
  // past them, and nothing else can know.
  useEffect(() => {
    if (answerable(step) && !isOutstanding(status, step)) {
      setStep((current) => (current === step ? next(step) : current));
    }
  }, [status, step]);

  const submitName = useCallback(() => {
    if (name.trim() === "") {
      setFailed("Scout needs something to call you.");
      return;
    }
    setFailed(null);
    onSetting("profile.display_name", name.trim());
  }, [name, onSetting]);

  const submitKey = useCallback(() => {
    setSaving(true);
    setFailed(null);
    onKey(provider, key)
      .then(() => {
        // Cleared first, then the provider is recorded and the core is asked to
        // look: the key exists in this component for exactly as long as it
        // takes to hand it over.
        setKey("");
        onSetting("provider", provider);
        onRefresh();
      })
      .catch((error: unknown) => {
        setFailed(error instanceof Error ? error.message : String(error));
      })
      .finally(() => {
        setSaving(false);
      });
  }, [key, provider, onKey, onSetting, onRefresh]);

  const chooseOffline = useCallback(() => {
    setKey("");
    onSetting("offline", true);
  }, [onSetting]);

  return (
    <section
      className="absolute inset-0 overflow-y-auto bg-slate-900 p-6 text-slate-100"
      aria-label="Set up Scout"
      data-testid="setup"
    >
      <ol className="mb-5 flex flex-wrap gap-x-3 gap-y-1 text-xs" aria-label="Setup steps">
        {ORDER.map((each) => (
          <li
            key={each}
            data-testid={`step-${each}`}
            aria-current={each === step ? "step" : undefined}
            className={each === step ? "font-semibold text-sky-300" : "text-slate-500"}
          >
            {LABELS[each]}
          </li>
        ))}
      </ol>

      {step === "name" && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            submitName();
          }}
        >
          <label className="block text-sm" htmlFor="setup-name">
            What should Scout call you?
          </label>
          <input
            className="mt-1 w-full rounded-md bg-slate-800 px-3 py-2 text-sm"
            id="setup-name"
            value={name}
            onChange={(event) => {
              setName(event.target.value);
            }}
          />
          <fieldset className="mt-4">
            <legend className="text-sm">Which language will you speak?</legend>
            {LANGUAGES.map((language) => (
              <button
                key={language.id}
                type="button"
                className="mt-2 mr-2 rounded-md bg-slate-700 px-3 py-1 text-sm hover:bg-slate-600"
                data-testid={`language-${language.id}`}
                onClick={() => {
                  onSetting("profile.language", language.id);
                }}
              >
                {language.name}
              </button>
            ))}
          </fieldset>
          <button
            className="mt-5 rounded-md bg-sky-700 px-4 py-2 text-sm hover:bg-sky-600"
            type="submit"
          >
            Continue
          </button>
        </form>
      )}

      {step === "hotkey" && (
        <div>
          <p>
            Hold <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>Space</kbd> and speak. Let go when you are
            done.
          </p>
          <p className="mt-3 text-sm text-slate-300" data-testid="mic-hint">
            Try it now: the orb lights up while Scout is listening, and the bar under it follows
            your voice. Nothing is recorded until you hold the key.
          </p>
          <button
            type="button"
            className="mt-5 rounded-md bg-sky-700 px-4 py-2 text-sm hover:bg-sky-600"
            data-testid="hotkey-works"
            onClick={() => {
              setStep(next("hotkey"));
            }}
          >
            That works
          </button>
        </div>
      )}

      {step === "provider" && (
        <div>
          <p>
            Scout answers questions through a model you choose. Paste a free key, or run a model on
            this laptop instead.
          </p>
          <label className="mt-4 block text-sm" htmlFor="setup-provider">
            Provider
          </label>
          <select
            className="mt-1 w-full rounded-md bg-slate-800 px-3 py-2 text-sm"
            id="setup-provider"
            value={provider}
            onChange={(event) => {
              setProvider(event.target.value);
            }}
          >
            {PROVIDERS.map((each) => (
              <option key={each.id} value={each.id}>
                {each.name}
              </option>
            ))}
          </select>
          <a
            href={PROVIDERS.find((each) => each.id === provider)?.free}
            target="_blank"
            rel="noreferrer"
            className="mt-2 inline-block text-sm text-sky-300 underline"
            data-testid="get-a-key"
          >
            Get a free key
          </a>
          <label className="mt-4 block text-sm" htmlFor="setup-key">
            Key
          </label>
          <input
            className="mt-1 w-full rounded-md bg-slate-800 px-3 py-2 font-mono text-sm"
            id="setup-key"
            type="password"
            value={key}
            autoComplete="off"
            spellCheck={false}
            onChange={(event) => {
              setKey(event.target.value);
            }}
          />
          <p className="mt-2 text-xs text-slate-400">
            The key is stored in Windows Credential Manager. It is never written to Scout&apos;s
            settings file, its database or its logs.
          </p>
          <button
            type="button"
            className="mt-4 rounded-md bg-sky-700 px-4 py-2 text-sm hover:bg-sky-600 disabled:bg-slate-700 disabled:text-slate-500"
            data-testid="store-key"
            disabled={saving || key.trim() === ""}
            onClick={submitKey}
          >
            {saving ? "Storing..." : "Store the key"}
          </button>
          <button
            type="button"
            className="mt-4 ml-2 rounded-md bg-slate-700 px-4 py-2 text-sm hover:bg-slate-600"
            data-testid="offline"
            onClick={chooseOffline}
          >
            Use a local model instead
          </button>
          <p className="mt-2 text-xs text-slate-400">
            A local model needs Ollama on this laptop, with a model in it that can use tools.
          </p>
          {offlineProblem === "" ? null : (
            <p role="alert" className="mt-2 text-sm text-amber-300" data-testid="offline-problem">
              {offlineProblem}
            </p>
          )}
        </div>
      )}

      {step === "models" && (
        <div>
          <p>
            Downloading the speech, voice and wake-word models. About 215 MB, once. Each one is
            checked against the digest Scout ships with.
          </p>
          <progress
            className="mt-4 w-full"
            data-testid="download"
            max={1}
            value={downloading ?? (status.models_missing.length === 0 ? 1 : 0)}
          />
          <p className="mt-2 text-sm" data-testid="models-left">
            {status.models_missing.length === 0
              ? "All models are installed."
              : `${String(status.models_total - status.models_missing.length)} of ${String(
                  status.models_total,
                )} installed`}
          </p>
          {problem !== null && (
            <div className="mt-4 text-sm text-amber-300" role="alert" data-testid="download-problem">
              <p>{problem}</p>
              <button
                type="button"
                className="mt-2 rounded-md bg-slate-700 px-3 py-1 text-sm hover:bg-slate-600"
                data-testid="retry-download"
                onClick={() => {
                  asked.current = false;
                  onModels();
                }}
              >
                Try again
              </button>
            </div>
          )}
        </div>
      )}

      {step === "privacy" && (
        <div data-testid="privacy">
          <h2 className="text-base font-semibold">
            What Scout can see, and what leaves this laptop
          </h2>
          <ul className="mt-3 list-disc space-y-2 pl-5 text-sm text-slate-300">
            <li>Your tasks, memories and history stay in one encrypted file on this laptop.</li>
            <li>
              Audio is never stored. It is transcribed and the recording is overwritten in memory.
            </li>
            <li>
              Only what you ask about reaches the model you chose, and anything taken from your
              screen or clipboard is shown to you before it is sent.
            </li>
            <li>
              Anything that sends data out, deletes something or shuts the laptop down asks you
              first, every time.
            </li>
            <li>Scout never runs as administrator.</li>
          </ul>
          <button
            type="button"
            className="mt-5 rounded-md bg-sky-700 px-4 py-2 text-sm hover:bg-sky-600"
            data-testid="understood"
            onClick={() => {
              setStep("demo");
            }}
          >
            Understood
          </button>
        </div>
      )}

      {step === "demo" && (
        <div data-testid="demo">
          <p className="text-sm">One last thing: try it.</p>
          <button
            type="button"
            className="mt-4 rounded-md bg-slate-700 px-4 py-2 text-sm hover:bg-slate-600"
            data-testid="run-demo"
            onClick={() => {
              onDemo(DEMO);
            }}
          >
            Run &ldquo;{DEMO}&rdquo;
          </button>
          <button
            type="button"
            className="mt-4 ml-2 rounded-md bg-sky-700 px-4 py-2 text-sm hover:bg-sky-600"
            data-testid="finish"
            onClick={onDone}
          >
            Finish setup
          </button>
        </div>
      )}

      {failed !== null && (
        <p className="mt-4 text-sm text-amber-300" role="alert" data-testid="setup-problem">
          {failed}
        </p>
      )}
    </section>
  );
}
