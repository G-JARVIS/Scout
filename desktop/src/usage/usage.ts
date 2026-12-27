// The usage numbers, as the core sends them (F23, T3.17).
//
// The core counts and works out the medians. What is here reads the rows and
// adds up a span of days, which is the only arithmetic the panel does.

/** The longest span the panel shows, and so what it asks the core for. */
export const DAYS = 30;

export const SPANS = [
  { days: 1, name: "Today" },
  { days: 7, name: "7 days" },
  { days: DAYS, name: "30 days" },
] as const;

export type Span = (typeof SPANS)[number]["days"];

export interface UsageDay {
  /** `YYYY-MM-DD`, where the user is. */
  day: string;
  commands: number;
  ok: number;
  tokens: number;
}

export interface RouteTime {
  days: number;
  route: string;
  medianMs: number;
  /** How many commands the median was worked out from. */
  commands: number;
}

export interface Usage {
  /** Oldest first, and today last. A day with nothing in it is there too. */
  days: UsageDay[];
  routes: RouteTime[];
  /** What today may cost in tokens, or null if the core did not say. */
  budget: number | null;
}

/** Read the rows. One that is not in the shape the protocol gives is left out. */
export function readUsage(rows: Record<string, unknown>[]): Usage {
  const usage: Usage = { days: [], routes: [], budget: null };
  for (const row of rows) {
    const { kind, day, days, commands, ok, tokens, route, median_ms } = row;
    if (kind === "budget" && typeof tokens === "number") {
      usage.budget = tokens;
    } else if (
      kind === "day" &&
      typeof day === "string" &&
      typeof commands === "number" &&
      typeof ok === "number" &&
      typeof tokens === "number"
    ) {
      usage.days.push({ day, commands, ok, tokens });
    } else if (
      kind === "route" &&
      typeof days === "number" &&
      typeof route === "string" &&
      typeof median_ms === "number" &&
      typeof commands === "number"
    ) {
      usage.routes.push({ days, route, medianMs: median_ms, commands });
    }
  }
  return usage;
}

export interface Summary {
  days: UsageDay[];
  commands: number;
  perDay: number;
  /** 0 to 100, or null when there was nothing to succeed at. */
  okPercent: number | null;
  routes: RouteTime[];
}

export function summarise(usage: Usage, span: Span): Summary {
  const days = usage.days.slice(-span);
  const commands = days.reduce((sum, each) => sum + each.commands, 0);
  const ok = days.reduce((sum, each) => sum + each.ok, 0);
  return {
    days,
    commands,
    perDay: days.length === 0 ? 0 : commands / days.length,
    // Down, so that one failure in a thousand does not read as none.
    okPercent: commands === 0 ? null : Math.floor((ok / commands) * 100),
    routes: usage.routes.filter((each) => each.days === span),
  };
}

export const ROUTE_WORDS: Record<string, string> = {
  rule: "Commands Scout knows",
  llm: "Questions for the model",
  dictation: "Dictation",
  panel: "Clicks",
};

export function seconds(ms: number): string {
  return `${(ms / 1000).toFixed(1)} s`;
}

/** "27 Dec", from a day that is already where the user is. */
export function dayText(day: string): string {
  const at = new Date(`${day}T00:00:00Z`);
  return Number.isNaN(at.getTime())
    ? day
    : at.toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" });
}
