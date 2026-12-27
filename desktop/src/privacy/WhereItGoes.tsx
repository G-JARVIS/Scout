/**
 * Says at all times whether what the user says leaves the laptop (F22 §4.7).
 *
 * Words and not a colour alone, and nothing at all until the core has said:
 * a guess here would be a promise.
 */
import type { JSX } from "react";

import type { ProviderChangedPayload } from "../ipc/generated";
import { whereText } from "./where";

export function WhereItGoes({
  provider,
}: {
  provider: ProviderChangedPayload | null;
}): JSX.Element | null {
  if (provider === null) return null;
  return (
    <p
      data-testid="where-it-goes"
      data-here={provider.local && provider.speech_local ? "true" : "false"}
      className="mt-1 w-fit max-w-full rounded-full bg-neutral-900/90 px-2 py-0.5 text-xs text-neutral-200"
    >
      {whereText(provider)}
    </p>
  );
}
