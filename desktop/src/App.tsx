/**
 * The shell's root component.
 *
 * It owns one thing: what the core says, turned into what the user sees. Every
 * decision is in `shell/session.ts`, every pixel is in `orb/` and `confirm/`,
 * and the connection itself is behind `CoreLink` -- two methods, neither of
 * which can reconnect or reach a token.
 *
 * `02-architecture.md` §3: the shell asks the core, it never acts itself. There
 * is nothing in this file that touches the machine.
 */
import { useCallback, useEffect, useReducer, type JSX } from "react";

import { ActionLogPanel } from "./actions/ActionLogPanel";
import { wireFilter } from "./actions/log";
import { BriefingBanner } from "./briefing/BriefingBanner";
import { CommandBox } from "./command/CommandBox";
import { ConfirmationPanel } from "./confirm/ConfirmationPanel";
import type { ConfirmationKind, ReminderFiredPayload } from "./ipc/generated";
import { Orb } from "./orb/Orb";
import { PrivacySettings } from "./privacy/PrivacySettings";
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
import type { CoreLink } from "./shell/link";
import {
  INITIAL,
  downloadFraction,
  mayAnswer,
  maySubmit,
  reduce,
  setupIsOpen,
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
  /**
   * Subscribes to the tray's Plugins item and returns the unsubscribe (T2.3).
   *
   * F10 §6: approving a plugin is a click in this screen and nothing else, so
   * there has to be a way to open it that no model can reach.
   */
  onPluginsRequested?: (open: () => void) => () => void;
  /** Subscribes to the tray's "What Scout remembers" item (T2.20). */
  onMemoryRequested?: (open: () => void) => () => void;
  /** Subscribes to the tray's "What Scout did" item (T3.2). */
  onLogRequested?: (open: () => void) => () => void;
  /** Subscribes to the tray's "Usage and privacy" item (T3.17). */
  onUsageRequested?: (open: () => void) => () => void;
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
  /** New versions of Scout: what is on offer, and how to take it (T3.18). */
  updates?: Updates;
}

/** F17 §4.1: how many rows of the action log are asked for at a time. */
const PAGE = 50;

export default function App({
  link,
  onCommandBox,
  onPluginsRequested,
  onMemoryRequested,
  onLogRequested,
  onUsageRequested,
  notify,
  storeProviderKey,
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
          ? { kind: "connected", muted: false }
          : { kind: "disconnected" },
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

  useEffect(() => {
    if (onPluginsRequested === undefined) return;
    return onPluginsRequested(() => {
      dispatch({ kind: "plugins.open" });
    });
  }, [onPluginsRequested]);

  useEffect(() => {
    if (onMemoryRequested === undefined) return;
    return onMemoryRequested(() => {
      dispatch({ kind: "memory.open" });
    });
  }, [onMemoryRequested]);

  useEffect(() => {
    if (onLogRequested === undefined) return;
    return onLogRequested(() => {
      dispatch({ kind: "log.open" });
    });
  }, [onLogRequested]);

  useEffect(() => {
    if (onUsageRequested === undefined) return;
    return onUsageRequested(() => {
      dispatch({ kind: "usage.open" });
    });
  }, [onUsageRequested]);

  // The first page is asked for whenever the panel would otherwise show
  // something else: it opened, the filter changed, or the core came back.
  const connected = state.view !== "disconnected";
  const { logOpen, logFilter } = state;
  useEffect(() => {
    if (link === undefined || !logOpen || !connected) return;
    link.send("query", { resource: "actions", filter: wireFilter(logFilter), limit: PAGE, cursor: null });
    dispatch({ kind: "log.asked", page: "first" });
  }, [link, logOpen, connected, logFilter]);

  // Asked again for every command that is counted: the medians are the core's to
  // work out, and `metrics.updated` holds only the day (F23 AC4).
  const { usageOpen, usageCounted } = state;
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
      dispatch({ kind: "box.submitted" });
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
      dispatch({ kind: "provider.asked" });
      link?.send("settings.set", { key, value });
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

  // The wizard is in front of everything while setup is outstanding: an orb
  // that cannot hear, answer or speak has nothing to show yet (§12).
  if (state.setup !== null && setupIsOpen(state)) {
    return (
      <main data-testid="scout-root" className="h-full w-full">
        <SetupWizard
          status={state.setup}
          downloading={state.download === null ? null : downloadFraction(state)}
          problem={state.models?.error ?? null}
          offlineProblem={state.providerProblem}
          onSetting={changeSetting}
          onKey={storeKey}
          onRefresh={() => {
            link?.send("setup.refresh", {});
          }}
          onModels={() => {
            link?.send("models.ensure", {});
          }}
          onDemo={(text) => {
            submit(text, state.sessionId);
          }}
          onDone={() => {
            link?.send("setup.completed", {});
          }}
        />
      </main>
    );
  }

  return (
    <main data-testid="scout-root" className="h-full w-full">
      <Orb view={state.view} level={state.level} />
      <WhereItGoes provider={state.provider} />
      {updates === undefined ? null : <UpdateNotice updates={updates} />}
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
      <BriefingBanner lines={state.briefing} onDismiss={dismissBriefing} />
      {state.partial === "" ? null : <p data-testid="caption">{state.partial}</p>}
      {state.confirmation === null ? null : (
        <ConfirmationPanel request={state.confirmation} draft={state.draft} onAnswer={answer} />
      )}
      {!state.pluginsOpen ? null : (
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
          onClose={() => {
            dispatch({ kind: "plugins.close" });
          }}
        />
      )}
      {state.proposal === null ? null : (
        <MemoryProposal proposal={state.proposal} onAnswer={answerProposal} />
      )}
      {!state.memoryOpen ? null : (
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
          onClose={() => {
            dispatch({ kind: "memory.close" });
          }}
        />
      )}
      {!state.logOpen ? null : (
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
          onUndo={(actionId) => {
            link?.send("action.undo", { action_id: actionId });
            dispatch({ kind: "log.undoing" });
          }}
          onVerify={() => {
            link?.send("actions.verify", {});
            dispatch({ kind: "log.checking" });
          }}
          onClose={() => {
            dispatch({ kind: "log.close" });
          }}
        />
      )}
      {!state.usageOpen ? null : (
        <UsagePanel
          usage={state.usage}
          onClose={() => {
            dispatch({ kind: "usage.close" });
          }}
        >
          <PrivacySettings
            provider={state.provider}
            problem={state.providerProblem}
            suggestionsOn={state.suggestionsOn}
            onSetting={changeSetting}
          />
        </UsagePanel>
      )}
      {!state.tasksOpen ? null : (
        <TaskPanel
          tasks={state.tasks}
          onUpdate={updateTask}
          onClose={() => {
            dispatch({ kind: "tasks.close" });
          }}
        />
      )}
      {!state.boxOpen ? null : (
        <CommandBox
          message={state.reply}
          sessionId={state.sessionId}
          onSubmit={submit}
          onClose={() => {
            dispatch({ kind: "box.close" });
          }}
        />
      )}
    </main>
  );
}
