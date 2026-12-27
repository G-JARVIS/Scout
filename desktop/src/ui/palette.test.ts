// Colours and sizes come from the design system. The files still to be rebuilt
// are named here, so that the list can only get shorter (T3.33).

import { readFileSync, readdirSync } from "node:fs";
import { join, sep } from "node:path";

import { expect, it } from "vitest";

const SRC = join(import.meta.dirname, "..");
const OLD =
  /\b(?:bg|text|border|ring)-(?:neutral|slate|gray|sky|blue|amber|red|emerald|green)-\d{2,3}|\btext-(?:xs|sm|base|lg|x?l)\b|\buppercase\b/;

const STILL_OLD: readonly string[] = [
  "actions/ActionLogPanel.tsx",
  "briefing/BriefingBanner.tsx",
  "memory/MemoryPanel.tsx",
  "memory/MemoryProposal.tsx",
  "plugins/PluginsPanel.tsx",
  "privacy/PrivacySettings.tsx",
  "privacy/WhereItGoes.tsx",
  "setup/SetupWizard.tsx",
  "suggestions/SuggestionCard.tsx",
  "tasks/TaskPanel.tsx",
  "updates/UpdateNotice.tsx",
  "usage/UsagePanel.tsx",
];

it("no screen brings colours or sizes of its own", () => {
  const files = readdirSync(SRC, { recursive: true, encoding: "utf8" })
    .filter((name) => name.endsWith(".tsx") && !name.endsWith(".test.tsx"))
    .filter((name) => OLD.test(readFileSync(join(SRC, name), "utf8")))
    .map((name) => name.split(sep).join("/"));
  expect(files.sort()).toEqual([...STILL_OLD].sort());
});
