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

import type { MicLevelPayload, SetupStatusPayload } from "../ipc/generated";
import { Button } from "../ui/Button";
import { SelectField, TextField } from "../ui/Field";
import { Notice } from "../ui/Notice";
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
  { value: "auto", label: "Work it out" },
  { value: "en", label: "English" },
  { value: "hinglish", label: "Hinglish" },
];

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
  /** The `language` setting as the core has it. */
  language: string;
  /** What the microphone test hears, once there has been one. */
  mic: MicLevelPayload | null;
  /** Open or close the microphone for the test. */
  onMicTest: (on: boolean) => void;
  /** The push-to-talk key, as a person says it. */
  hotkey: string;
  /** Why that key does nothing, or null. */
  hotkeyProblem: string | null;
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
  language,
  mic,
  onMicTest,
  hotkey,
  hotkeyProblem,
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

  // The microphone does not stay open behind a step the user has left.
  useEffect(() => {
    if (step !== "hotkey") return undefined;
    return () => {
      onMicTest(false);
    };
  }, [step, onMicTest]);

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
      className="absolute inset-0 overflow-y-auto bg-bg p-6 text-body text-ink"
      aria-label="Set up Scout"
      data-testid="setup"
    >
      <ol className="mb-6 flex flex-wrap gap-x-4 gap-y-1 text-label" aria-label="Setup steps">
        {ORDER.map((each) => (
          <li
            key={each}
            data-testid={`step-${each}`}
            aria-current={each === step ? "step" : undefined}
            className={each === step ? "font-semibold text-ink underline" : "text-quiet"}
          >
            {LABELS[each]}
          </li>
        ))}
      </ol>

      {step === "name" && (
        <form
          className="flex flex-col items-start gap-4"
          onSubmit={(event) => {
            event.preventDefault();
            submitName();
          }}
        >
          <TextField
            label="What should Scout call you?"
            value={name}
            onChange={(event) => {
              setName(event.target.value);
            }}
          />
          <SelectField
            label="The language you speak"
            help="Naming it is faster than letting Scout work it out."
            value={language}
            options={
              LANGUAGES.some((each) => each.value === language)
                ? LANGUAGES
                : [...LANGUAGES, { value: language, label: language }]
            }
            onChange={(value) => {
              onSetting("language", value);
            }}
          />
          <Button kind="primary" type="submit">
            Continue
          </Button>
        </form>
      )}

      {step === "hotkey" && (
        <div className="flex flex-col items-start gap-4">
          <p>Speak, and the bar should move. Nothing is recorded.</p>
          <Button
            onClick={() => {
              onMicTest(!(mic?.running ?? false));
            }}
          >
            {mic?.running ? "Stop the test" : "Test the microphone"}
          </Button>
          <div
            role="meter"
            aria-label="Microphone level"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round((mic?.level ?? 0) * 100)}
            className="h-2 w-full overflow-hidden rounded-full border border-edge bg-raised"
          >
            <div className="quick h-full bg-ink" style={{ width: `${String((mic?.level ?? 0) * 100)}%` }} />
          </div>
          {mic?.problem ? <Notice kind="problem">{mic.problem}</Notice> : null}
          <p data-testid="mic-hint">
            {hotkeyProblem === null
              ? `Once the downloads are done, hold ${hotkey} and speak. Let go when you are done.`
              : `${hotkeyProblem} You can choose another in Settings after setup.`}
          </p>
          <Button
            kind="primary"
            data-testid="hotkey-works"
            onClick={() => {
              setStep(next("hotkey"));
            }}
          >
            Continue
          </Button>
        </div>
      )}

      {step === "provider" && (
        <div className="flex flex-col items-start gap-4">
          <p>
            Scout answers questions through a model you choose. Paste a free key, or run a model on
            this laptop instead.
          </p>
          <SelectField<string>
            label="Provider"
            value={provider}
            options={PROVIDERS.map((each) => ({ value: each.id, label: each.name }))}
            onChange={setProvider}
          />
          <a
            href={PROVIDERS.find((each) => each.id === provider)?.free}
            target="_blank"
            rel="noreferrer"
            className="underline"
            data-testid="get-a-key"
          >
            Get a free key
          </a>
          <TextField
            label="Key"
            help="The key is stored in Windows Credential Manager. It is never written to Scout's settings file, its database or its logs."
            type="password"
            value={key}
            spellCheck={false}
            onChange={(event) => {
              setKey(event.target.value);
            }}
          />
          <div className="flex flex-wrap gap-2">
            <Button
              kind="primary"
              data-testid="store-key"
              disabled={saving || key.trim() === ""}
              onClick={submitKey}
            >
              {saving ? "Storing" : "Store the key"}
            </Button>
            <Button data-testid="offline" onClick={chooseOffline}>
              Use a local model instead
            </Button>
          </div>
          <p className="text-label text-quiet">
            A local model needs Ollama on this laptop, with a model in it that can use tools.
          </p>
          {offlineProblem === "" ? null : (
            <div data-testid="offline-problem">
              <Notice kind="problem">{offlineProblem}</Notice>
            </div>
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
            className="mt-4 w-full accent-ink"
            data-testid="download"
            max={1}
            value={downloading ?? (status.models_missing.length === 0 ? 1 : 0)}
          />
          <p className="mt-2" data-testid="models-left">
            {status.models_missing.length === 0
              ? "All models are installed."
              : `${String(status.models_total - status.models_missing.length)} of ${String(
                  status.models_total,
                )} installed`}
          </p>
          {problem !== null && (
            <div className="mt-4 flex flex-col items-start gap-2" data-testid="download-problem">
              <Notice kind="problem">{problem}</Notice>
              <Button
                data-testid="retry-download"
                onClick={() => {
                  asked.current = false;
                  onModels();
                }}
              >
                Try again
              </Button>
            </div>
          )}
        </div>
      )}

      {step === "privacy" && (
        <div data-testid="privacy">
          <h2 className="text-title font-semibold">
            What Scout can see, and what leaves this laptop
          </h2>
          <ul className="mt-4 mb-6 list-disc space-y-2 pl-6">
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
          <Button
            kind="primary"
            data-testid="understood"
            onClick={() => {
              setStep("demo");
            }}
          >
            Understood
          </Button>
        </div>
      )}

      {step === "demo" && (
        <div className="flex flex-col items-start gap-4" data-testid="demo">
          <p>One last thing: try it.</p>
          <Button
            data-testid="run-demo"
            onClick={() => {
              onDemo(DEMO);
            }}
          >
            Run &ldquo;{DEMO}&rdquo;
          </Button>
          <Button
            kind="primary"
            data-testid="finish"
            onClick={onDone}
          >
            Finish setup
          </Button>
        </div>
      )}

      {failed !== null && (
        <div className="mt-4" data-testid="setup-problem">
          <Notice kind="problem">{failed}</Notice>
        </div>
      )}
    </section>
  );
}
