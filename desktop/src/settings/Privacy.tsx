/** What is hidden, what is kept, and the way out with all of it (F18 §4.7 to §4.9). */
import { useState, type JSX } from "react";

import type { DataErasePayload } from "../ipc/generated";
import type { DataState } from "../shell/session";
import { Button } from "../ui/Button";
import { TextField } from "../ui/Field";
import { Notice } from "../ui/Notice";
import { Choice, First, Group, Text, Toggle, valueOf, type Option, type Settings } from "./controls";

const KEPT: readonly Option[] = [
  { value: 7, label: "7 days" },
  { value: 30, label: "30 days" },
  { value: 90, label: "90 days" },
  { value: 180, label: "180 days" },
  { value: 365, label: "A year" },
  { value: null, label: "For good" },
];
const days = (value: unknown): string => `${String(value)} days`;

export interface PrivacyProps {
  settings: Settings;
  data: DataState;
  onExport: () => void;
  onErase: (scope: DataErasePayload["scope"], keys: boolean) => void;
  onForgetLastHour: () => void;
  onSignOut: () => void;
}

export function Privacy({
  settings,
  data,
  onExport,
  onErase,
  onForgetLastHour,
  onSignOut,
}: PrivacyProps): JSX.Element {
  const [showing, setShowing] = useState(false);
  return (
    <>
      <Group title="What a model is shown">
        <Toggle
          settings={settings}
          of="mask_sensitive"
          label="Hide numbers and passwords"
          onChange={(on) => {
            if (on) settings.set("mask_sensitive", true);
            else setShowing(true);
          }}
        />
        {showing ? (
          <First
            yes="Stop hiding them"
            no="Keep hiding them"
            onYes={() => {
              setShowing(false);
              settings.set("mask_sensitive", false);
            }}
            onNo={() => {
              setShowing(false);
            }}
          >
            <p>
              Phone, Aadhaar, PAN and card numbers, e-mail addresses, passwords and keys on your
              screen or clipboard will go to the model as they are, when you ask about them.
            </p>
          </First>
        ) : null}
      </Group>
      <Folders settings={settings} />
      <Group title="How long things are kept">
        <Choice settings={settings} of="retention.conversations_days" label="Conversations" options={KEPT} other={days} />
        <Choice
          settings={settings}
          of="retention.actions_days"
          label="The log of what Scout did"
          help="At least as long as conversations."
          options={KEPT}
          other={days}
        />
        <Choice settings={settings} of="retention.metrics_days" label="Usage numbers" options={KEPT} other={days} />
        <Choice settings={settings} of="retention.logs_days" label="Technical logs" options={KEPT} other={days} />
      </Group>
      <Group title="Take your data with you">
        <p className="text-label text-quiet">
          Everything Scout has stored, in one zip that any program can read. It is not locked, so
          keep it somewhere safe.
        </p>
        <div>
          <Button disabled={data.waiting !== null} onClick={onExport}>
            {data.waiting === "export" ? "Writing the file" : "Export everything"}
          </Button>
        </div>
        {data.path === "" ? null : (
          <p role="status" data-testid="export-path" className="text-label break-all">
            It is here: {data.path}
          </p>
        )}
      </Group>
      <Group title="Scout’s browser window">
        <p className="text-label text-quiet">
          Sites you signed in to there stay signed in until you sign out here.
        </p>
        <div>
          <Button disabled={data.waiting !== null} onClick={onSignOut}>
            Sign out of all sites
          </Button>
        </div>
        {data.signedOut === null ? null : data.signedOut ? (
          <p role="status" className="text-label text-quiet">
            You are signed out of every site.
          </p>
        ) : (
          <Notice kind="problem">Some of it could not be removed. Close Scout and try again.</Notice>
        )}
      </Group>
      <Group title="Delete">
        {data.problem === "" ? null : <Notice kind="problem">{data.problem}</Notice>}
        <Erased data={data} />
        <LastHour onForget={onForgetLastHour} />
        <Erase
          name="Delete all memories"
          waiting={data.waiting !== null}
          onErase={() => {
            onErase("memories", false);
          }}
        >
          Everything Scout remembers about you goes, pinned memories too. Conversations and the log
          stay. This cannot be undone.
        </Erase>
        <Erase
          name="Delete everything"
          asksKeys
          waiting={data.waiting !== null}
          onErase={(keys) => {
            onErase("all", keys);
          }}
        >
          Conversations, memories, tasks, modes and the log of what Scout did all go. Then Scout
          starts again, as if it were new. The speech models, the plugins you added and the
          settings file stay. This cannot be undone.
        </Erase>
      </Group>
    </>
  );
}

/** What could not be removed is said by name, wherever the user is by then. */
export function Erased({ data }: { data: DataState }): JSX.Element | null {
  if (data.erased === null) return null;
  const { left } = data.erased;
  return left.length === 0 ? (
    <p role="status" className="text-label text-quiet">
      It is deleted.
    </p>
  ) : (
    <Notice kind="problem">
      These could not be deleted, because something else is using them: {left.join(", ")}
    </Notice>
  );
}

/** The usual three folders, or the ones the user named (F19). */
function Folders({ settings }: { settings: Settings }): JSX.Element {
  const now = valueOf(settings, "file_folders");
  const named = Array.isArray(now) ? now.filter((each) => typeof each === "string") : null;
  const problem = settings.refused["file_folders"];
  return (
    <Group title="Folders Scout may look in">
      {named === null ? (
        <p className="text-label text-quiet">
          Desktop, Documents and Downloads. Adding a folder replaces these with your own list.
        </p>
      ) : (
        <ul className="flex flex-col gap-1">
          {named.map((folder) => (
            <li key={folder} className="flex items-center justify-between gap-3">
              <span className="text-label break-all">{folder}</span>
              <Button
                kind="quiet"
                aria-label={`Stop looking in ${folder}`}
                onClick={() => {
                  settings.set(
                    "file_folders",
                    named.filter((each) => each !== folder),
                  );
                }}
              >
                Remove
              </Button>
            </li>
          ))}
          {named.length === 0 ? (
            <li className="text-label text-quiet">None. Scout cannot look for files.</li>
          ) : null}
        </ul>
      )}
      <Text
        label="Add a folder"
        value=""
        placeholder="C:\Work"
        answered={settings.listed}
        problem={problem}
        onCommit={(folder) => {
          settings.set("file_folders", [...(named ?? []), folder]);
        }}
      />
      {named === null ? null : (
        <div>
          <Button
            kind="quiet"
            onClick={() => {
              settings.set("file_folders", null);
            }}
          >
            Use the usual folders again
          </Button>
        </div>
      )}
    </Group>
  );
}

function LastHour({ onForget }: { onForget: () => void }): JSX.Element {
  const [done, setDone] = useState(false);
  return (
    <div className="flex items-center justify-between gap-3">
      <p className="text-label text-quiet">
        {done ? "What Scout learned in the last hour is forgotten." : "What Scout learned about you in the last hour."}
      </p>
      <Button
        onClick={() => {
          onForget();
          setDone(true);
        }}
      >
        Forget the last hour
      </Button>
    </div>
  );
}

const WORD = "DELETE";

function Erase({
  name,
  asksKeys = false,
  waiting,
  onErase,
  children,
}: {
  name: string;
  asksKeys?: boolean;
  waiting: boolean;
  onErase: (keys: boolean) => void;
  children: string;
}): JSX.Element {
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [keys, setKeys] = useState(false);
  const close = (): void => {
    setOpen(false);
    setTyped("");
    setKeys(false);
  };
  if (!open) {
    return (
      <div>
        <Button
          disabled={waiting}
          onClick={() => {
            setOpen(true);
          }}
        >
          {name}
        </Button>
      </div>
    );
  }
  return (
    <form
      aria-label={name}
      className="flex flex-col gap-3 rounded-card border border-asking bg-raised p-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (typed !== WORD || waiting) return;
        onErase(keys);
        close();
      }}
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        close();
      }}
    >
      <p className="font-semibold">{name}?</p>
      <p>{children}</p>
      {asksKeys ? (
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            className="size-5"
            checked={keys}
            onChange={(event) => {
              setKeys(event.target.checked);
            }}
          />
          Remove my model keys from Windows as well
        </label>
      ) : null}
      <TextField
        autoFocus
        label={`Type ${WORD} to go on`}
        value={typed}
        onChange={(event) => {
          setTyped(event.target.value);
        }}
      />
      <div className="flex flex-wrap gap-2">
        <Button onClick={close}>Keep it</Button>
        <Button type="submit" disabled={typed !== WORD || waiting}>
          {name}
        </Button>
      </div>
    </form>
  );
}
