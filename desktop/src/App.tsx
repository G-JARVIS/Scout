/**
 * Scout's own window: what the core says, turned into what the user sees.
 *
 * Every decision is in `shell/session.ts` and the connection is behind `CoreLink`,
 * two methods, neither of which can reconnect or reach a token. `02-architecture.md`
 * §3: the shell asks the core, it never acts itself. The orb has its own window.
 */
import { useCallback, useEffect, useReducer, useRef, useState, type JSX } from "react";

import { ActionLogPanel } from "./actions/ActionLogPanel";
import { wireFilter } from "./actions/log";
import { BriefingBanner } from "./briefing/BriefingBanner";
import { CommandBox } from "./command/CommandBox";
import { ConfirmationPanel } from "./confirm/ConfirmationPanel";
import { Conversation } from "./conversation/Conversation";
import type {
  ConfirmationKind,
  ReminderFiredPayload,
  SettingsListedPayload,
} from "./ipc/generated";
import { spoken } from "./settings/hotkeys";
import { Erased } from "./settings/Privacy";
import { SettingsScreen } from "./settings/SettingsScreen";
import type { Hotkey } from "./shell/hotkey";
import { applyTheme, isThemeChoice } from "./ui/theme";
import { WhereItGoes } from "./privacy/WhereItGoes";
import { PluginsPanel } from "./plugins/PluginsPanel";
import { MemoryPanel } from "./memory/MemoryPanel";
import { MemoryProposal } from "./memory/MemoryProposal";
import { SuggestionCard } from "./suggestions/SuggestionCard";
import { SetupWizard } from "./setup/SetupWizard";
import { TaskPanel } from "./tasks/TaskPanel";
import { UsagePanel } from "./usage/UsagePanel";
import { DAYS } from "./usage/usage";
import { UpdateNotice } from "./updates/UpdateNotice";
import type { Updates } from "./updates/updates";
import { TopBar } from "./shell/TopBar";
import type { CoreLink } from "./shell/link";
import {
  INITIAL,
  downloadFraction,
  mayAnswer,
  maySubmit,
  reduce,
  setupIsOpen,
  type Screen,
} from "./shell/session";

export interface AppProps {
  /** How to reach the core. Without one the orb shows that nothing is running. */
  link?: CoreLink;
  /**
   * Subscribes to the Ctrl+Space event and returns the unsubscribe (T1.9).
   *
   * Injected rather than imported so this file stays free of Tauri: the shell
   * entry point supplies it, and a test supplies a function it can call.
   */
  onCommandBox?: (open: () => void) => () => void;
  /** The window this is drawn in. A question brings it forward, and Escape puts it away. */
  scoutWindow?: {
    raise(asking: boolean): void;
    settle(done: boolean): void;
    hide(): void;
    /** In front and with the focus, for what cannot go on without the user. */
    open(): void;
  };
  /** "Settings" in the tray. */
  onSettings?: (open: () => void) => () => void;
  /** The push-to-talk key, which Windows gives and can refuse (F18). */
  hotkey?: Pick<Hotkey, "change" | "onProblem">;
  /**
   * Raises a desktop notification (F14 §4.4).
   *
   * Injected for the same reason as `onCommandBox`: this file stays free of
   * Tauri, so a test can watch what would have been shown. A notification
   * carries the title and nothing else -- F14 §6, because anyone looking at
   * the screen can read it.
   */
  notify?: (title: string, body: string) => void;
  /**
   * Stores a provider key, for the fourth step of setup (T2.41).
   *
   * Injected like the rest, and for one more reason: this is the only thing
   * the shell does with a secret. `05-ipc-protocol.md` §8 forbids sending one
   * in a frame, so the key goes to a Tauri command that runs
   * `scout keys set --stdin` -- and a test can watch what it was given without
   * a Credential Manager anywhere near it.
   */
  storeProviderKey?: (provider: string, key: string) => Promise<void>;
  removeProviderKey?: (provider: string) => Promise<void>;
  /** New versions of Scout: what is on offer, and how to take it (T3.18). */
  updates?: Updates;
}

/** F17 §4.1: how many rows of the action log are asked for at a time. */
const PAGE = 50;

export default function App({
  link,
  onCommandBox,
  scoutWindow,
  notify,
  storeProviderKey,
  removeProviderKey,
  onSettings,
  hotkey,
  updates,
}: AppProps): JSX.Element {
  const [state, dispatch] = useReducer(reduce, INITIAL);

  useEffect(() => {
    if (link === undefined) return;
    const stopFrames = link.onFrame((frame) => {
      dispatch({ kind: "frame", frame });
    });
    const stopStatus = link.onStatus((status) => {
      dispatch(
        status.state === "running"
          ? { kind: "connected" }
          : {
              kind: "disconnected",
              failed: status.state === "failed" ? "Scout could not start. Quit it, and open it again." : "",
            },
      );
    });
    return () => {
      stopFrames();
      stopStatus();
    };
  }, [link]);

  useEffect(() => {
    if (onCommandBox === undefined) return;
    return onCommandBox(() => {
      dispatch({ kind: "box.open" });
    });
  }, [onCommandBox]);

  useEffect(
    () =>
      onSettings?.(() => {
        dispatch({ kind: "go", to: "settings" });
      }),
    [onSettings],
  );

  const [hotkeyProblem, setHotkeyProblem] = useState<string | null>(null);
  useEffect(() => hotkey?.onProblem(setHotkeyProblem), [hotkey]);

  const theme = state.settings?.settings.find((row) => row.key === "theme")?.value;
  useEffect(() => (isThemeChoice(theme) ? applyTheme(theme) : undefined), [theme]);

  // A question has to be seen, wherever Scout's window was (F9 §4.4). A question
  // that only wants a word back is shown too, but does not stay in front.
  const asking = state.confirmation?.confirmation_id ?? null;
  const resting = state.view === "idle" || state.view === "disconnected";
  const raised = useRef(false);
  useEffect(() => {
    if (scoutWindow === undefined) return;
    if (asking !== null) {
      raised.current = true;
      scoutWindow.raise(true);
    } else if (raised.current) {
      // Not away before Scout has finished: a draft is typed into the window that was
      // in front, and the core gets back to it from this one (F13 §4.3).
      raised.current = !resting;
      scoutWindow.settle(resting);
    }
  }, [scoutWindow, asking, resting]);
  useEffect(() => {
    if (link === undefined || scoutWindow === undefined) return;
    return link.onFrame((frame) => {
      if (frame.type === "clarification.requested") scoutWindow.raise(false);
    });
  }, [link, scoutWindow]);

  // The first page is asked for whenever the panel would otherwise show
  // something else: it opened, the filter changed, or the core came back.
  const connected = state.view !== "disconnected";
  const { open, logFilter } = state;
  const logOpen = open === "log";
  useEffect(() => {
    if (link === undefined || !logOpen || !connected) return;
    link.send("query", { resource: "actions", filter: wireFilter(logFilter), limit: PAGE, cursor: null });
    dispatch({ kind: "log.asked", page: "first" });
  }, [link, logOpen, connected, logFilter]);

  // Asked again for every command that is counted: the medians are the core's to
  // work out, and `metrics.updated` holds only the day (F23 AC4).
  const { usageCounted } = state;
  const usageOpen = open === "usage";
  useEffect(() => {
    if (link === undefined || !usageOpen || !connected) return;
    link.send("query", { resource: "metrics", filter: { days: DAYS }, limit: 200, cursor: null });
  }, [link, usageOpen, usageCounted, connected]);

  useEffect(() => {
    if (link === undefined || notify === undefined) return;
    return link.onFrame((frame) => {
      if (frame.type !== "reminder.fired") return;
      const payload = frame.payload as unknown as ReminderFiredPayload;
      // "Submit the form" at nine in the morning, with nothing to say it was
      // due last night, is a reminder the user reads as now (F14 §4.5).
      notify(payload.late ? "Reminder (late)" : "Reminder", payload.title);
    });
  }, [link, notify]);

  const updateTask = useCallback(
    (taskId: string, status: "done" | "cancelled") => {
      link?.send("tasks.updated", { task_id: taskId, status });
    },
    [link],
  );

  const updateMemory = useCallback(
    (memoryId: string, op: "edit" | "pin" | "unpin" | "forget", content?: string) => {
      link?.send("memories.updated", {
        memory_id: memoryId,
        op,
        content: content ?? null,
      });
    },
    [link],
  );

  const answerProposal = useCallback(
    (proposalId: string, approved: boolean) => {
      link?.send("memory.approved", { proposal_id: proposalId, approved });
      dispatch({ kind: "memory.answered" });
    },
    [link],
  );

  const answerPlugin = useCallback(
    (pluginId: string, granted: boolean) => {
      // The permissions sent back are the ones that were on screen, from the
      // row the core listed -- the whole set or none of it (F10 §4.3).
      const requestId = state.pluginRequests[pluginId];
      const row = state.plugins.find((plugin) => plugin.plugin_id === pluginId);
      if (requestId === undefined || row === undefined) return;

      link?.send("plugin.permission.answered", {
        request_id: requestId,
        granted,
        permissions: granted ? row.permissions : [],
      });
      dispatch({ kind: "plugins.answered", pluginId });
    },
    [link, state.pluginRequests, state.plugins],
  );

  const dismissBriefing = useCallback(() => {
    // Told to the core as well as hidden here: the core is the one speaking,
    // and a banner that disappears while Scout keeps talking is worse than no
    // banner at all (F16 AC5).
    link?.send("briefing.dismissed", {});
    dispatch({ kind: "briefing.dismissed" });
  }, [link]);

  const submit = useCallback(
    (text: string, sessionId: string | null) => {
      // F3 §6, and the reason this check is here rather than in the box:
      // typing is not a confirmation. A command typed while the Guard is
      // waiting is a second request, not an answer to the first.
      if (!maySubmit(state)) return;

      link?.send("command.submit", { text, session_id: sessionId });
      dispatch({ kind: "box.submitted", id: crypto.randomUUID(), text });
    },
    [link, state],
  );

  const answer = useCallback(
    (granted: boolean, kind: ConfirmationKind, typedText?: string) => {
      // Checked here as well as in the panel: F9 §6 says the buttons are
      // exactly `accepts`, and a check that lives only in the component
      // drawing the buttons is a check that moves with the buttons.
      const confirmation = state.confirmation;
      if (confirmation === null || !mayAnswer(state, kind)) return;

      link?.send("confirmation.answered", {
        confirmation_id: confirmation.confirmation_id,
        granted,
        kind,
        typed_text: typedText ?? null,
      });
      dispatch({ kind: "answered" });
    },
    [link, state],
  );

  const changeSetting = useCallback(
    (key: string, value: unknown) => {
      dispatch({ kind: "setting.asked", key, id: link?.send("settings.set", { key, value }) });
    },
    [link],
  );

  const suggestion = state.suggestion;
  const answerSuggestion = useCallback(
    (accepted: boolean) => {
      if (suggestion === null) return;
      link?.send("suggestion.answered", { suggestion_id: suggestion.suggestion_id, accepted });
      dispatch({ kind: "suggestion.over" });
    },
    [link, suggestion],
  );
  const dropSuggestion = useCallback(() => {
    dispatch({ kind: "suggestion.over" });
  }, []);

  const storeKey = useCallback(
    async (provider: string, key: string): Promise<void> => {
      if (storeProviderKey === undefined) {
        throw new Error("this build cannot store a key");
      }
      await storeProviderKey(provider, key);
    },
    [storeProviderKey],
  );

  const removeKey = useCallback(
    async (provider: string): Promise<void> => {
      if (removeProviderKey === undefined) throw new Error("this build cannot remove a key");
      await removeProviderKey(provider);
    },
    [removeProviderKey],
  );
  const lookAgain = useCallback(() => {
    // A key was stored or removed, which the core cannot see happen.
    link?.send("setup.refresh", {});
  }, [link]);

  const testMicrophone = useCallback(
    (on: boolean) => {
      link?.send("mic.test", { on });
    },
    [link],
  );

  const changeHotkey = useCallback(
    async (combination: string): Promise<void> => {
      await hotkey?.change(combination, (taken) => {
        changeSetting("hotkey", taken);
      });
    },
    [hotkey, changeSetting],
  );

  const undo = useCallback(
    (actionId: string) => {
      link?.send("action.undo", { action_id: actionId });
      dispatch({ kind: "log.undoing" });
    },
    [link],
  );

  const go = useCallback((to: Screen) => {
    dispatch({ kind: "go", to });
  }, []);
  const back = useCallback(() => {
    go("talk");
  }, [go]);

  // Escape stops what is running, then closes what is open, then puts the window
  // away (08-design-system.md §8). Stopping comes first: it is the one in a hurry.
  const wizard = state.setup !== null && setupIsOpen(state);
  const busy = connected && state.view !== "idle";
  const briefed = state.briefing.length > 0;
  const escape = useCallback(() => {
    if (busy) link?.send("cancel", { session_id: null, source: "escape" });
    // The key that dismisses a briefing has done its work.
    else if (briefed || wizard) return;
    else if (open !== "talk") back();
    else scoutWindow?.hide();
  }, [back, briefed, busy, link, open, scoutWindow, wizard]);
  useEffect(() => {
    const press = (event: KeyboardEvent): void => {
      if (event.key === "Escape" && !event.defaultPrevented) escape();
    };
    window.addEventListener("keydown", press);
    return () => {
      window.removeEventListener("keydown", press);
    };
  }, [escape]);

  // Scout can start with its window closed. Setup, and a Scout that cannot start, are
  // not things to find out by clicking.
  const stuck = wizard || state.failed !== "";
  useEffect(() => {
    if (stuck) scoutWindow?.open();
  }, [scoutWindow, stuck]);

  // The wizard is in front of everything while setup is outstanding: there is
  // nothing to talk to that can hear, answer or speak yet (§12).
  if (state.setup !== null && wizard) {
    return (
      <main data-testid="scout-root" className="h-full w-full">
        {state.data.erased !== null && state.data.erased.left.length > 0 ? (
          <div className="p-4">
            <Erased data={state.data} />
          </div>
        ) : null}
        <SetupWizard
          status={state.setup}
          downloading={state.download === null ? null : downloadFraction(state)}
          problem={state.models?.error ?? null}
          offlineProblem={state.providerProblem}
          onSetting={changeSetting}
          onKey={storeKey}
          onRefresh={lookAgain}
          onModels={() => {
            link?.send("models.ensure", {});
          }}
          onDemo={(text) => {
            submit(text, state.sessionId);
          }}
          onDone={() => {
            link?.send("setup.completed", {});
          }}
          language={textSetting(state.settings, "language", "auto")}
          mic={state.mic}
          onMicTest={testMicrophone}
          hotkey={spoken(textSetting(state.settings, "hotkey", "ctrl+alt+space"))}
          hotkeyProblem={hotkeyProblem}
        />
      </main>
    );
  }

  const waiting =
    state.confirmation !== null
      ? "Answer the question first."
      : connected
        ? ""
        : "Scout is not running.";

  return (
    <main data-testid="scout-root" className="flex h-full w-full flex-col overflow-hidden">
      <TopBar view={state.view} muted={state.muted} open={open} onGo={go} />

      {state.confirmation !== null ? null : open === "talk" ? (
        <Conversation
          entries={state.conversation}
          partial={state.partial}
          empty={state.failed === "" ? emptyWords(state.settings, hotkeyProblem) : state.failed}
          onUndo={undo}
        />
      ) : open === "settings" ? (
        <SettingsScreen
          section={state.section}
          onSection={(section) => {
            dispatch({ kind: "go", to: "settings", section });
          }}
          listed={state.settings}
          connected={connected}
          refused={state.settingRefused}
          onSet={changeSetting}
          modes={state.modes}
          onSaveMode={(mode) => {
            dispatch({ kind: "setting.asked", key: "modes", id: link?.send("modes.saved", mode) });
          }}
          onDeleteMode={(id) => {
            link?.send("modes.deleted", { id });
          }}
          hotkeyProblem={hotkeyProblem}
          onHotkey={changeHotkey}
          provider={state.provider}
          problem={state.providerProblem}
          onStoreKey={async (provider, key) => {
            await storeKey(provider, key);
            lookAgain();
          }}
          onRemoveKey={async (provider) => {
            await removeKey(provider);
            lookAgain();
          }}
          data={state.data}
          onExport={() => {
            link?.send("data.export", { scope: "all" });
            dispatch({ kind: "data.asked", what: "export" });
          }}
          onErase={(scope, keys) => {
            // The word was typed: the button that calls this is off until it was.
            link?.send("data.erase", { scope, confirm_text: "DELETE", keys });
            dispatch({ kind: "data.asked", what: "erase" });
          }}
          onForgetLastHour={() => {
            link?.send("memories.forget_recent", { minutes: 60 });
          }}
          plugins={
            <PluginsPanel
              plugins={state.plugins}
              onAnswer={answerPlugin}
              onSetEnabled={(pluginId, enabled) => {
                link?.send("plugins.set_enabled", { plugin_id: pluginId, enabled });
              }}
              onRemove={(pluginId) => {
                link?.send("plugins.remove", { plugin_id: pluginId });
              }}
              onRescan={() => {
                link?.send("plugins.rescan", {});
              }}
            />
          }
        />
      ) : open === "memory" ? (
        <MemoryPanel
          memories={state.memories}
          onEdit={(memoryId, content) => {
            updateMemory(memoryId, "edit", content);
          }}
          onPin={(memoryId, pinned) => {
            updateMemory(memoryId, pinned ? "pin" : "unpin");
          }}
          onForget={(memoryId) => {
            updateMemory(memoryId, "forget");
          }}
          onForgetRecent={(minutes) => {
            link?.send("memories.forget_recent", { minutes });
          }}
          onClose={back}
        />
      ) : open === "log" ? (
        <ActionLogPanel
          rows={state.logRows}
          filter={state.logFilter}
          plugins={state.plugins}
          loading={state.logAsked.length > 0}
          more={state.logCursor !== null}
          note={state.logNote}
          check={state.logCheck}
          onFilter={(filter) => {
            dispatch({ kind: "log.filter", filter });
          }}
          onMore={() => {
            link?.send("query", {
              resource: "actions",
              filter: wireFilter(state.logFilter),
              limit: PAGE,
              cursor: state.logCursor,
            });
            dispatch({ kind: "log.asked", page: "more" });
          }}
          onUndo={undo}
          onVerify={() => {
            link?.send("actions.verify", {});
            dispatch({ kind: "log.checking" });
          }}
          onClose={back}
        />
      ) : open === "usage" ? (
        <UsagePanel usage={state.usage} onClose={back} />
      ) : (
        <TaskPanel tasks={state.tasks} onUpdate={updateTask} onClose={back} />
      )}

      <div className="flex max-h-[45vh] shrink-0 flex-col gap-2 overflow-y-auto px-4 pb-2 empty:hidden">
        {updates === undefined ? null : <UpdateNotice updates={updates} />}
        <BriefingBanner lines={state.briefing} onDismiss={dismissBriefing} />
        {state.proposal === null ? null : (
          <MemoryProposal proposal={state.proposal} onAnswer={answerProposal} />
        )}
        {suggestion === null ? null : (
          <SuggestionCard
            offer={suggestion}
            onAnswer={answerSuggestion}
            onStop={() => {
              answerSuggestion(false);
              changeSetting("suggestions", false);
            }}
            onGone={dropSuggestion}
          />
        )}
      </div>

      {state.confirmation === null ? null : (
        // Alone, with all the room there is: it has to be read before it is answered.
        <ConfirmationPanel
          // A new question starts again: nothing typed, and not to be allowed yet.
          key={state.confirmation.confirmation_id}
          request={state.confirmation}
          draft={state.draft}
          onAnswer={answer}
        />
      )}
      <CommandBox
        asked={state.boxAsked}
        waiting={waiting}
        sessionId={state.sessionId}
        onSubmit={submit}
        onClose={escape}
      />
      <WhereItGoes provider={state.provider} />
    </main>
  );
}

function textSetting(settings: SettingsListedPayload | null, key: string, otherwise: string): string {
  const value = settings?.settings.find((row) => row.key === key)?.value;
  return typeof value === "string" && value !== "" ? value : otherwise;
}

/** How to begin, with the key as it is set now, and only if it works. */
function emptyWords(settings: SettingsListedPayload | null, problem: string | null): string {
  const key = settings?.settings.find((row) => row.key === "hotkey")?.value;
  const name = typeof key === "string" && key !== "" ? spoken(key) : "the hotkey";
  return problem === null
    ? `Hold ${name} and speak, or type below.`
    : `Type below. To speak, first choose another key in Settings: ${name} is taken.`;
}
