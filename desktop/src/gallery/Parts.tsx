import { useState, type JSX } from "react";

import { Button } from "../ui/Button";
import { SelectField, Switch, TextField } from "../ui/Field";
import { Notice } from "../ui/Notice";
import { Card, Panel } from "../ui/Surface";

const LANGUAGES = [
  { value: "auto", label: "Auto" },
  { value: "en", label: "English" },
  { value: "hinglish", label: "Hinglish" },
] as const;

type Language = (typeof LANGUAGES)[number]["value"];

export function Parts(): JSX.Element {
  const [spoken, setSpoken] = useState(true);
  const [humour, setHumour] = useState(false);
  const [language, setLanguage] = useState<Language>("auto");

  return (
    <main className="mx-auto grid max-w-4xl grid-cols-2 gap-6 p-6">
      <Panel title="Voice" aside={<Button kind="quiet">Close</Button>}>
        <div className="flex flex-col gap-4">
          <SelectField
            label="Language"
            help="Auto works out the language of every sentence."
            value={language}
            options={LANGUAGES}
            onChange={setLanguage}
          />
          <Switch
            label="Spoken replies"
            help="The text is always on screen."
            on={spoken}
            onChange={setSpoken}
          />
          <Switch label="Humour" on={humour} onChange={setHumour} />
          <Notice>This applies from the next start.</Notice>
        </div>
      </Panel>

      <Panel title="Move notes.pdf to College?">
        <div className="flex flex-col gap-4">
          <Card label="What will run">
            <p>files.move</p>
            <p className="text-label text-quiet">Changes something. You can undo it.</p>
          </Card>
          <div className="flex gap-2">
            <Button>Leave it</Button>
            <Button kind="primary">Move the file</Button>
          </div>
        </div>
      </Panel>

      <Panel title="You">
        <div className="flex flex-col gap-4">
          <TextField label="Your name" help="Scout greets you with it." placeholder="Asha" />
          <TextField
            label="Hotkey"
            defaultValue="Ctrl+Space"
            problem="Another app is using this one. Choose a different one."
          />
        </div>
      </Panel>

      <Panel title="Type">
        <p className="text-setup font-semibold">Say it, and it is done</p>
        <p className="text-title font-semibold">What Scout did</p>
        <p className="text-body">Assignment ka reminder kal subah 9 baje laga do.</p>
        <p className="text-body">मेरा नाम आशा है।</p>
        <p className="text-label text-quiet">Today, 9:41</p>
      </Panel>
    </main>
  );
}
