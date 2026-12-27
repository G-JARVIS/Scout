// Where the user's words go, in words (F22 §4.7, T3.15).
//
// The core says which provider it uses and whether that is this laptop. What is
// here only puts it into a sentence, and never promises more than it was told.
import type { ProviderChangedPayload } from "../ipc/generated";

const COMPANIES: Record<string, string> = { gemini: "Google Gemini", groq: "Groq" };

/** "gemini/gemini-2.5-flash" is a name for a log. This is one for a person. */
function company(name: string): string {
  const [kind = name] = name.split("/");
  // An Ollama on another computer: whose it is, is the address.
  const at = / at (\S+)$/.exec(name)?.[1];
  return at === undefined ? (COMPANIES[kind] ?? kind) : `Ollama at ${at}`;
}

/** The line under the orb, which is always there. */
export function whereText(provider: ProviderChangedPayload): string {
  const { name, local, speech_local } = provider;
  const voice = speech_local ? "" : "Voice goes to Groq";
  if (name === null) return voice === "" ? "No model set up" : `No model set up. ${voice}`;
  if (local) return voice === "" ? "On this laptop only" : `${voice}, the rest stays here`;
  const sent = `Sent to ${company(name)}`;
  return voice === "" || company(name) === "Groq" ? sent : `${sent}. ${voice}`;
}
