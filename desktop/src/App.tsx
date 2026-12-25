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

import { BriefingBanner } from "./briefing/BriefingBanner";
import { CommandBox } from "./command/CommandBox";
import { ConfirmationPanel } from "./confirm/ConfirmationPanel";
import type { ConfirmationKind } from "./ipc/generated";
import { Orb } from "./orb/Orb";
import type { CoreLink } from "./shell/link";
import { INITIAL, mayAnswer, maySubmit, reduce } from "./shell/session";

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
}

export default function App({ link, onCommandBox }: AppProps): JSX.Element {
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

  return (
    <main data-testid="scout-root" className="h-full w-full">
      <Orb view={state.view} level={state.level} />
      <BriefingBanner lines={state.briefing} onDismiss={dismissBriefing} />
      {state.partial === "" ? null : <p data-testid="caption">{state.partial}</p>}
      {state.confirmation === null ? null : (
        <ConfirmationPanel request={state.confirmation} onAnswer={answer} />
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
