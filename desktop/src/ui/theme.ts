// Which theme is on: the user's choice, or Windows' when they left it to Windows.

/** `settings.theme`, as the core stores it. */
export type ThemeChoice = "system" | "dark" | "light";

export function isThemeChoice(value: unknown): value is ThemeChoice {
  return value === "system" || value === "dark" || value === "light";
}

/**
 * Puts a theme on the page and returns how to stop.
 *
 * Only "same as Windows" listens for a change. A chosen theme stays chosen
 * when Windows changes its own at sunset.
 */
export function applyTheme(
  choice: ThemeChoice,
  root: HTMLElement = document.documentElement,
): () => void {
  if (choice !== "system") {
    root.dataset["theme"] = choice;
    return () => undefined;
  }

  const light = window.matchMedia("(prefers-color-scheme: light)");
  const follow = (): void => {
    root.dataset["theme"] = light.matches ? "light" : "dark";
  };
  follow();
  light.addEventListener("change", follow);
  return () => {
    light.removeEventListener("change", follow);
  };
}
