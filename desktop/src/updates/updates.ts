// A new version: what is on offer, and the order it is installed in (T3.18).
//
// Looking for one is the Rust side's, by itself, every six hours. Installing one
// starts here and only from the button, because `07-quality.md` §8 has it wait for
// the user.

export interface UpdateStatus {
  current: string;
  /** The version on offer, or null. */
  version: string | null;
  notes: string | null;
  /** This version is older than the oldest one that is supported. */
  tooOld: boolean;
}

/** What the interface needs. Supplied by `shell/start.ts`, or by a test. */
export interface Updates {
  status(): Promise<UpdateStatus>;
  onChange(listener: () => void): () => void;
  install(version: string): Promise<void>;
}

/** The two halves of an install that are the shell's. */
export interface Steps {
  /** Fetch that version and check that Scout signed it. */
  download(version: string): Promise<void>;
  /** Run it. Scout closes, so this only comes back when it failed. */
  install(): Promise<void>;
}

/**
 * Install a version the user agreed to.
 *
 * The core is running until the download has been checked, so a refused one costs
 * nothing. Then it is stopped, because Windows will not replace a file in use.
 */
export async function installUpdate(
  version: string,
  steps: Steps,
  core: { stop(): Promise<void>; start(): Promise<void> },
): Promise<void> {
  await steps.download(version);
  await core.stop();
  try {
    await steps.install();
  } catch (problem) {
    await core.start();
    throw problem;
  }
}

const text = (value: unknown): string | null => (typeof value === "string" ? value : null);

/** Read what `update_status` returned. Anything odd is nothing on offer. */
export function readStatus(reply: unknown): UpdateStatus {
  const fields: Record<string, unknown> =
    typeof reply === "object" && reply !== null ? { ...reply } : {};
  return {
    current: text(fields["current"]) ?? "",
    version: text(fields["version"]),
    notes: text(fields["notes"]),
    tooOld: fields["too_old"] === true,
  };
}
