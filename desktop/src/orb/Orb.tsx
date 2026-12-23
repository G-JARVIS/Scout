// The orb itself (T1.26).
//
// It renders a state and a level and nothing else: no socket, no timers, no
// decisions. F9 §7 says nothing the orb displays is logged by the shell, which
// is easiest to guarantee in a component that cannot reach a log.

import { appearanceFor, diameterFor, levelFor, type OrbView } from "./state";

export interface OrbProps {
  view: OrbView;
  /** The microphone level from `state.changed`, or null when there is none. */
  level?: number | null;
  onClick?: () => void;
}

export function Orb({ view, level = null, onClick }: OrbProps): React.JSX.Element {
  const appearance = appearanceFor(view);
  const drawn = levelFor(view, level);
  const diameter = diameterFor(drawn);

  return (
    <button
      type="button"
      // The state is on the element so an integration test and a stylesheet
      // can both see it without reading colours out of a computed style.
      data-state={appearance.token}
      data-animated={appearance.animated ? "true" : "false"}
      aria-label={appearance.label}
      title={appearance.label}
      onClick={onClick}
      className="scout-orb"
      style={{
        width: `${String(diameter)}px`,
        height: `${String(diameter)}px`,
        backgroundColor: appearance.colour,
        borderRadius: "50%",
        border: "none",
        // Click-through is a window-level property on Windows; the cursor is
        // the part a component can honestly express.
        cursor: appearance.clickThrough ? "default" : "pointer",
        transition: "width 80ms linear, height 80ms linear, background-color 160ms linear",
      }}
    />
  );
}
