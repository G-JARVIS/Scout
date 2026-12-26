import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import App from "./App";
import {
  onCommandBox,
  onMemoryRequested,
  onPluginsRequested,
  startShell,
  storeProviderKey,
} from "./shell/start";
import { notifyReminder } from "./tasks/notify";
import "./index.css";

const container = document.getElementById("root");
if (container === null) {
  throw new Error("index.html is missing the #root element");
}

// The core is started before the interface is drawn, so the orb's first state
// is the real one rather than a guess that has to be corrected.
const { link } = startShell();

createRoot(container).render(
  <StrictMode>
    <App
      link={link}
      onCommandBox={onCommandBox}
      onPluginsRequested={onPluginsRequested}
      onMemoryRequested={onMemoryRequested}
      storeProviderKey={storeProviderKey}
      notify={(title, body) => {
        void notifyReminder(title, body);
      }}
    />
  </StrictMode>,
);
