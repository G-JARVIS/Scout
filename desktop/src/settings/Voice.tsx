import { useState, type JSX } from "react";

import { Choice, First, Group, Text, Toggle, valueOf, type Settings } from "./controls";

export function Voice({ settings }: { settings: Settings }): JSX.Element {
  const [leaving, setLeaving] = useState(false);
  return (
    <>
      <Group title="Listening">
        <Choice
          settings={settings}
          of="language"
          label="The language you speak"
          help="Naming it is faster than letting Scout work it out."
          options={[
            { value: "auto", label: "Work it out" },
            { value: "en", label: "English" },
            { value: "hinglish", label: "Hinglish" },
          ]}
          other={(value) => (value === "hi" ? "Hindi" : String(value))}
        />
        <Choice
          settings={settings}
          of="stt_engine"
          label="Where speech becomes text"
          options={[
            { value: "local", label: "On this laptop" },
            { value: "groq", label: "At Groq" },
          ]}
          onChange={(value) => {
            // The recording itself would leave. That is said first (F18 §4.7).
            if (value === "groq") setLeaving(true);
            else settings.set("stt_engine", value);
          }}
        />
        {leaving ? (
          <First
            yes="Send recordings to Groq"
            no="Keep them here"
            onYes={() => {
              setLeaving(false);
              settings.set("stt_engine", "groq");
            }}
            onNo={() => {
              setLeaving(false);
            }}
          >
            <p>
              The recording of your voice will leave this laptop and go to Groq, each time you
              speak to Scout. Anything heard in the background goes with it.
            </p>
            <p>It needs a Groq key, which you can add under Model.</p>
          </First>
        ) : null}
      </Group>
      <Group title="Speaking">
        <Toggle settings={settings} of="spoken_replies" label="Read replies aloud" />
        <Choice
          settings={settings}
          of="speech_rate"
          label="Speed"
          options={[
            { value: 0.8, label: "Slower" },
            { value: 1, label: "Normal" },
            { value: 1.25, label: "Faster" },
            { value: 1.5, label: "Fastest" },
          ]}
          other={(value) => `${String(value)} times normal`}
        />
        <Choice
          settings={settings}
          of="reply_length"
          label="How much is read aloud"
          help="All of it is always on the screen."
          options={[
            { value: "short", label: "One sentence" },
            { value: "normal", label: "Two sentences" },
          ]}
        />
        <Toggle
          settings={settings}
          of="humour"
          label="A little humour"
          help="Never when something went wrong."
        />
      </Group>
      <Group title="Sounds">
        <Toggle settings={settings} of="chime_on_wake" label="When Scout hears its name" />
        <Toggle settings={settings} of="chime_on_done" label="When something is done" />
      </Group>
    </>
  );
}

const CUSTOM = "custom:";

/** The word that starts Scout, when the user wants one (F1). */
export function WakeWord({ settings }: { settings: Settings }): JSX.Element {
  const now = valueOf(settings, "wake_word");
  const [own, setOwn] = useState(false);
  const file = typeof now === "string" && now.startsWith(CUSTOM) ? now.slice(CUSTOM.length) : null;
  return (
    <Group title="Wake word">
      <p className="text-label text-quiet">
        While this is on, the microphone is open and Scout listens for one phrase. What it hears
        before the phrase is not kept and does not leave this laptop.
      </p>
      <Choice
        settings={settings}
        of="wake_word"
        label="Start by voice"
        options={[
          { value: "off", label: "Off" },
          { value: "bundled", label: "When I say Hey Jarvis" },
          ...(file === null ? [{ value: CUSTOM, label: "With a phrase of my own" }] : []),
        ]}
        other={() => "With a phrase of my own"}
        onChange={(value) => {
          // Nothing to turn on until the file has a name.
          setOwn(value === CUSTOM);
          if (value !== CUSTOM) settings.set("wake_word", value);
        }}
      />
      {own || file !== null ? (
        <Text
          label="Its model file"
          help="A file ending in .onnx, in Scout's models folder."
          value={file ?? ""}
          answered={settings.listed}
          onCommit={(name) => {
            settings.set("wake_word", CUSTOM + name);
          }}
        />
      ) : null}
      <Toggle
        settings={settings}
        of="wake_word_on_battery"
        label="Also on battery"
        help="It uses a little power all the time."
      />
    </Group>
  );
}
