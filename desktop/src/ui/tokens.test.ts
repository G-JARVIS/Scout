// The design system in code against the one in the specification (08 §1, §2, §5),
// and its contrast worked out rather than trusted (WCAG 2.2, AA).

import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

const HERE = import.meta.dirname;
const css = readFileSync(join(HERE, "tokens.css"), "utf8");
const sheet = readFileSync(join(HERE, "..", "index.css"), "utf8");
const spec = readFileSync(join(HERE, "../../../docs/specs/08-design-system.md"), "utf8");

type Tokens = Record<string, string>;
type Theme = "dark" | "light";
type Rgb = readonly [number, number, number];

function block(selector: string): Tokens {
  const start = css.indexOf(`${selector} {`);
  expect(start).toBeGreaterThan(-1);
  const body = css.slice(start, css.indexOf("}", start));
  return Object.fromEntries(
    [...body.matchAll(/--([\w-]+):\s*([^;]+);/g)].map((found) => [found[1] ?? "", found[2] ?? ""]),
  );
}

const dark = block(":root");
const themes: Record<Theme, Tokens> = {
  dark,
  light: { ...dark, ...block(':root[data-theme="light"]') },
};

function rgb(hex: string): Rgb {
  const digits = /^#([0-9a-f]{6})$/i.exec(hex)?.[1];
  if (digits === undefined) throw new Error(`${hex} is not a six-digit colour`);
  const at = (from: number): number => Number.parseInt(digits.slice(from, from + 2), 16);
  return [at(0), at(2), at(4)];
}

function luminance(colour: Rgb): number {
  const [r, g, b] = colour.map((channel) => {
    const share = channel / 255;
    return share <= 0.04045 ? share / 12.92 : ((share + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(one: Rgb, other: Rgb): number {
  const [light, darker] = [luminance(one), luminance(other)].sort((a, b) => b - a) as [
    number,
    number,
  ];
  return (light + 0.05) / (darker + 0.05);
}

function token(theme: Theme, name: string): string {
  const value = themes[theme][name];
  if (value === undefined) throw new Error(`there is no --${name}`);
  return value;
}

/** The cells of a table row in the specification that begins with `name`. */
function row(name: string): string[] {
  const line = spec.split("\n").find((each) => each.startsWith(`| \`${name}\` |`));
  if (line === undefined) throw new Error(`08-design-system.md has no row for ${name}`);
  return line.split("|").map((cell) => cell.trim().toLowerCase());
}

describe.each(["dark", "light"] as const)("the %s theme", (theme) => {
  const column = theme === "dark" ? 2 : 3;

  it.each(["bg", "raised", "edge", "text", "text-quiet", "focus", "asking"])(
    "has the specification's %s",
    (name) => {
      expect(row(name)[column]).toBe(`\`${token(theme, name)}\``);
    },
  );

  it.each([
    ["text", "bg", 4.5],
    ["text", "raised", 4.5],
    ["text-quiet", "bg", 4.5],
    ["text-quiet", "raised", 4.5],
    ["asking", "bg", 3],
    ["asking", "raised", 3],
    ["edge", "bg", 3],
    ["edge", "raised", 3],
    ["focus", "bg", 3],
    ["focus", "raised", 3],
  ])("shows %s on %s at AA", (front, behind, least) => {
    const found = contrast(rgb(token(theme, front)), rgb(token(theme, behind)));
    expect(found).toBeGreaterThanOrEqual(least);
  });
});

it("shows white on both ends of the accent at AA", () => {
  for (const end of ["accent-from", "accent-to"]) {
    expect(contrast([255, 255, 255], rgb(token("dark", end)))).toBeGreaterThanOrEqual(4.5);
    expect(row("accent")[2]).toContain(token("dark", end));
  }
});

it("has the specification's four sizes of type and no others", () => {
  const inSpec = [...spec.matchAll(/^\| (\d+) px \| (\d+) px \|/gm)].map((f) => [f[1], f[2]]);
  const inCode = [
    ...sheet.matchAll(/--text-\w+: (\d+)px;\s+--text-\w+--line-height: (\d+)px;/g),
  ].map((f) => [f[1], f[2]]);
  expect(inCode).toHaveLength(4);
  expect(inCode).toEqual(inSpec);
});

it("moves for as long as the specification says, and not at all when asked", () => {
  expect(["quick", "panel", "orb"].map((name) => token("dark", name))).toEqual(
    [...spec.matchAll(/^\| .+ \| (\d+) ms \|$/gm)].map((found) => `${found[1] ?? ""}ms`),
  );
  const still = css.slice(css.indexOf("prefers-reduced-motion"));
  expect([...still.matchAll(/--(quick|panel|orb): 0ms;/g)]).toHaveLength(3);
});

it("fetches nothing: every font is a file of the app", () => {
  const sources = [...sheet.matchAll(/url\("([^"]+)"\)/g)].map((found) => found[1]);
  expect(sources.length).toBeGreaterThan(0);
  for (const source of sources) expect(source).toMatch(/^@fontsource-variable\/inter\/files\//);
});
