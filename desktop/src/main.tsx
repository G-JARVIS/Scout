import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import App from "./App";
import {
  onCommandBox,
  onSettings,
  removeProviderKey,
  scoutWindow,
  startShell,
  storeProviderKey,
} from "./shell/start";
import { notifyReminder } from "./tasks/notify";
import { applyTheme } from "./ui/theme";
import "./index.css";

const container = document.getElementById("root");
if (container === null) {
  throw new Error("index.html is missing the #root element");
}

// Dark until the core says which theme was chosen.
applyTheme("dark");

// The core is started before the interface is drawn, so the orb's first state
// is the real one rather than a guess that has to be corrected.
const { link, updates, hotkey } = startShell();

createRoot(container).render(
  <StrictMode>
    <App
      link={link}
      onCommandBox={onCommandBox}
      scoutWindow={scoutWindow}
      storeProviderKey={storeProviderKey}
      removeProviderKey={removeProviderKey}
      onSettings={onSettings}
      hotkey={hotkey}
      updates={updates}
      notify={(title, body) => {
        void notifyReminder(title, body);
      }}
    />
  </StrictMode>,
);
