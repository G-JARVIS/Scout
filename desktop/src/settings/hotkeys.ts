/** Reading and writing a hotkey: `ctrl+alt+space`, as the core stores it. */

const MODIFIERS: Record<string, string> = { ctrl: "Ctrl", alt: "Alt", shift: "Shift" };

/** As it is printed on the keys: `Ctrl+Alt+Space`. */
export function spoken(hotkey: string): string {
  return hotkey
    .split("+")
    .map((part) => MODIFIERS[part] ?? part.charAt(0).toUpperCase() + part.slice(1))
    .join("+");
}

type Press = Pick<KeyboardEvent, "code" | "ctrlKey" | "altKey" | "shiftKey">;

/**
 * The combination held down now, or null while it is only Ctrl, Alt or Shift, or a
 * key no hotkey can have. Whether it is a good one is the core's to say.
 */
export function pressed({ code, ctrlKey, altKey, shiftKey }: Press): string | null {
  // By its place and not its letter, which Shift and the keyboard's language change.
  const key = /^(?:Key([A-Z])|Digit(\d)|(F\d{1,2})|(Space))$/.exec(code);
  if (key === null) return null;
  const name = (key[1] ?? key[2] ?? key[3] ?? "space").toLowerCase();
  const held = [ctrlKey ? "ctrl" : "", altKey ? "alt" : "", shiftKey ? "shift" : ""];
  return [...held.filter((each) => each !== ""), name].join("+");
}
