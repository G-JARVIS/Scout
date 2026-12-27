// The parts of the interface on one page, for looking at while developing.
// `gallery.html?theme=light` shows the other theme. Not in the build: Vite
// builds `index.html` and nothing else.

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { applyTheme, isThemeChoice } from "../ui/theme";
import "../index.css";
import { Parts } from "./Parts";

const asked = new URLSearchParams(window.location.search).get("theme");
applyTheme(isThemeChoice(asked) ? asked : "dark");

const container = document.getElementById("root");
if (container === null) throw new Error("gallery.html is missing the #root element");
createRoot(container).render(
  <StrictMode>
    <Parts />
  </StrictMode>,
);
