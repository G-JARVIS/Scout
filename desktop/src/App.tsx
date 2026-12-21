/**
 * The shell's root component.
 *
 * Deliberately empty: T0.4 asks for one window and a tray icon and nothing
 * else. The orb (F9), chat and action-log panels (F17), settings and
 * onboarding (F18) each arrive with their own task, and all of their state
 * comes over the IPC WebSocket described in docs/specs/05-ipc-protocol.md.
 */
import type { JSX } from "react";

export default function App(): JSX.Element {
  return <main data-testid="scout-root" className="h-full w-full" />;
}
