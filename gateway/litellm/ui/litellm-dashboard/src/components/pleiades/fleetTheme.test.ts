import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const PAGES = [
  "ClusterScreen.tsx",
  "ClusterCards.tsx",
  "ClusterCharts.tsx",
  "WorkersScreen.tsx",
  "WorkerParts.tsx",
  "AddWorkerDialog.tsx",
  "usePanelFormats.ts",
  "FleetScreen.tsx",
  "WorkerDetailScreen.tsx",
  "WorkerModelsTab.tsx",
  "WorkerMeasurementsTab.tsx",
  "WorkerActivityTab.tsx",
  "WorkerSettingsTab.tsx",
  "AddModelPanel.tsx",
  "PushBanner.tsx",
  "WorkerErrorNote.tsx",
  "MeasurementTables.tsx",
  "FitStatusBadge.tsx",
  "workerErrorMessage.ts",
  "../../lib/pleiades/workerDetailLogic.ts",
];
const read = (file: string) => readFileSync(join(__dirname, file), "utf8");

const COLOR_LITERALS: [string, RegExp][] = [
  ["hex color", /#[0-9a-fA-F]{3,8}\b/],
  ["color function", /\b(rgba?|hsla?|oklch|oklab|lab|lch|color-mix)\(/],
  ["palette class", /\b(?:bg|text|border|fill|stroke|ring|from|to|via)-(?:red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|slate|gray|zinc|neutral|stone)-\d{2,3}\b/],
  ["black or white", /\b(?:bg|text|border|fill|stroke)-(?:white|black)\b/],
  ["arbitrary color", /\b(?:bg|text|border|fill|stroke)-\[[^\]]*\]/],
  ["style color", /(?:color|background|backgroundColor|fill|stroke)\s*:\s*["'`](?!var\(--[\w-]+\)["'`])/],
  ["color keyword", /\b(?:fill|stroke)="(?!var\(--[\w-]+\)|none")[^"]*"/],
];

describe("Cluster and Workers pages colors", () => {
  it.each(PAGES)("%s takes every color from Theme_Tokens", (file) => {
    const found = COLOR_LITERALS.filter(([, pattern]) => pattern.test(read(file))).map(([label]) => label);
    expect(found).toEqual([]);
  });

  it.each(PAGES)("%s keeps the destructive token off text", (file) => {
    const textUses = read(file)
      .split("\n")
      .filter((line) => /\btext-destructive\b|variant="destructive"/.test(line) && !line.includes("aria-hidden"));
    expect(textUses).toEqual([]);
  });

  it.each([...PAGES, "fleetTestData.ts"])("%s has no letter outside English", (file) => {
    expect(read(file).match(/[^ -~\s]/g) ?? []).toEqual([]);
  });
});

type Tokens = Record<string, string>;
const lastBlock = (css: string, selector: RegExp): Tokens => {
  const body = [...css.matchAll(selector)].at(-1)?.[1] ?? "";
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
const TEXT_ON_FILL: [string, string][] = [
  ["primary-foreground", "primary"],
  ["secondary-foreground", "secondary"],
  ["muted-foreground", "muted"],
  ["foreground", "background"],
];
const MARKS_ON_CARD = ["chart-1", "chart-2", "chart-3", "chart-4", "chart-5", "destructive", "muted-foreground"];

describe.each(Object.keys(THEMES))("Cluster and Workers pages contrast in the %s theme", (theme) => {
  const tokens = THEMES[theme];
  it("reads the Pleiades theme tokens", () => {
    expect(tokens.card).toMatch(/^#/);
    MARKS_ON_CARD.forEach((name) => expect(tokens[name]).toMatch(/^#/));
  });
  it.each(TEXT_ON_CARD)("text color %s on the card has at least 4.5:1", (name) => {
    expect(contrast(tokens[name], tokens.card)).toBeGreaterThanOrEqual(4.5);
  });
  it.each(MARKS_ON_CARD)("chart mark, state dot or bar %s on the card has at least 3:1", (name) => {
    expect(contrast(tokens[name], tokens.card)).toBeGreaterThanOrEqual(3);
  });
  it.each(TEXT_ON_FILL)("text color %s on %s has at least 4.5:1", (foreground, fill) => {
    expect(contrast(tokens[foreground], tokens[fill])).toBeGreaterThanOrEqual(4.5);
  });
  it.each(["chart-1", "chart-2"])("keeps the bar %s visible on its muted track", (name) => {
    expect(contrast(tokens[name], tokens.muted)).toBeGreaterThanOrEqual(3);
  });
  it("keeps the popover text readable in the tooltip", () => {
    expect(contrast(tokens["card-foreground"], tokens.card)).toBeGreaterThanOrEqual(4.5);
  });
});
