/**
 * The top of Scout's window: what it is doing, and the way to everything else.
 */
import type { JSX } from "react";

import { nameOf, type OrbView } from "../orb/state";
import { SCREENS, type Screen } from "./session";

const NAMES: Record<Screen, string> = {
  talk: "Talk",
  log: "Activity",
  tasks: "Tasks",
  memory: "Memory",
  usage: "Usage",
  settings: "Settings",
};

export interface TopBarProps {
  view: OrbView;
  muted: boolean;
  open: Screen;
  onGo: (screen: Screen) => void;
}

export function TopBar({ view, muted, open, onGo }: TopBarProps): JSX.Element {
  return (
    <header className="shrink-0 border-b border-hairline px-4 pt-3 pb-2">
      <p role="status" data-testid="state" data-state={view} className="flex items-center gap-2">
        <span
          aria-hidden="true"
          className={`size-2 shrink-0 rounded-full ${view === "confirming" ? "bg-asking" : "bg-edge"}`}
        />
        <span className="font-semibold">{nameOf(view)}</span>
        {muted ? <span className="text-label text-quiet">Microphone off</span> : null}
      </p>
      <nav aria-label="Scout" className="mt-1 -ml-2 flex flex-wrap">
        {SCREENS.map((screen) => (
          <button
            key={screen}
            type="button"
            aria-current={screen === open ? "page" : undefined}
            onClick={() => {
              onGo(screen);
            }}
            className="quick min-h-8 rounded-card px-2 text-label text-quiet hover:text-ink aria-[current=page]:font-semibold aria-[current=page]:text-ink"
          >
            {NAMES[screen]}
          </button>
        ))}
      </nav>
    </header>
  );
}
