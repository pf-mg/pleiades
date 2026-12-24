import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const COMPONENT_FILES = ["QuotasScreen.tsx", "UserDetailScreen.tsx", "QuotaParts.tsx"];
const read = (file: string) => readFileSync(join(__dirname, file), "utf8");

const COLOR_LITERALS: [string, RegExp][] = [
  ["hex color", /#[0-9a-fA-F]{3,8}\b/],
  ["color function", /\b(rgba?|hsla?|oklch|oklab|lab|lch|color-mix)\(/],
  ["palette class", /\b(?:bg|text|border|fill|stroke|ring|from|to|via)-(?:red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|slate|gray|zinc|neutral|stone)-\d{2,3}\b/],
  ["black or white", /\b(?:bg|text|border|fill|stroke)-(?:white|black)\b/],
  ["arbitrary color", /\b(?:bg|text|border|fill|stroke)-\[[^\]]*\]/],
  ["style color", /(?:color|background|backgroundColor|fill|stroke)\s*:\s*["'`]/],
];

describe("Quotas page and User_Detail colors", () => {
  it.each(COMPONENT_FILES)("%s takes every color from Theme_Tokens", (file) => {
    const source = read(file);
    const found = COLOR_LITERALS.filter(([, pattern]) => pattern.test(source)).map(([label]) => label);
    expect(found).toEqual([]);
  });

  it.each(COMPONENT_FILES)("%s uses the destructive token only on decorative icons, never as a text color", (file) => {
    const textUses = read(file)
      .split("\n")
      .filter((line) => /\btext-destructive\b|variant="destructive"/.test(line) && !line.includes("aria-hidden"));
    expect(textUses).toEqual([]);
  });
});

type Tokens = Record<string, string>;

const lastBlock = (css: string, selector: RegExp): Tokens => {
  const blocks = [...css.matchAll(selector)];
  const body = blocks.at(-1)?.[1] ?? "";
  return Object.fromEntries([...body.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)].map((m) => [m[1], m[2]]));
};

const css = readFileSync(join(__dirname, "../../app/globals.css"), "utf8");
const THEMES: Record<string, Tokens> = {
  light: lastBlock(css, /(?:^|\n):root\s*\{([^}]*)\}/g),
  dark: lastBlock(css, /(?:^|\n)\.dark\s*\{([^}]*)\}/g),
};

const channel = (value: number) => {
  const v = value / 255;
  return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
};
const luminance = (hex: string) => {
  const [r, g, b] = [1, 3, 5].map((i) => channel(parseInt(hex.slice(i, i + 2), 16)));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a: string, b: string) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

const TEXT_ON_CARD = ["card-foreground", "foreground", "muted-foreground"];
const MARKS_ON_CARD = ["chart-1", "chart-2", "destructive", "primary"];

describe.each(Object.keys(THEMES))("Quotas page and User_Detail contrast in the %s theme", (theme) => {
  const tokens = THEMES[theme];

  it("reads the Pleiades theme tokens", () => {
    expect(tokens.card).toMatch(/^#/);
    expect(tokens["chart-1"]).toMatch(/^#/);
  });

  it.each(TEXT_ON_CARD)("text color %s on the card has at least 4.5:1", (name) => {
    expect(contrast(tokens[name], tokens.card)).toBeGreaterThanOrEqual(4.5);
  });

  it.each(MARKS_ON_CARD)("chart mark %s on the card has at least 3:1", (name) => {
    expect(contrast(tokens[name], tokens.card)).toBeGreaterThanOrEqual(3);
  });

  it("keeps the progress bar marks visible on their track", () => {
    expect(contrast(tokens.primary, tokens.muted)).toBeGreaterThanOrEqual(3);
    expect(contrast(tokens.destructive, tokens.muted)).toBeGreaterThanOrEqual(3);
  });
});
