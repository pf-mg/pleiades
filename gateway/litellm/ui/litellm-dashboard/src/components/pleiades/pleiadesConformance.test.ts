import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const FILES = [
  "PauseIndicator.tsx",
  "useNow.ts",
  "workerListSelectors.ts",
  "workerModelsJoin.ts",
  "ModelsScreen.tsx",
  "../PleiadesNav.tsx",
  "../../app/(dashboard)/pleiades-fleet/page.tsx",
  "../../app/(dashboard)/pleiades-cluster/page.tsx",
  "../../lib/pleiades/api.ts",
  "../../lib/pleiades/logic.ts",
  "../../lib/pleiades/types.ts",
  "../../i18n/formats.ts",
  "../common/ThemeSwitch.tsx",
  "../common/LanguageBadge.tsx",
  "../common/LanguageSelector.tsx",
  "../../theme/ThemeProvider.tsx",
];
const read = (file: string) => readFileSync(join(__dirname, file), "utf8");

const COLOR_LITERALS: [string, RegExp][] = [
  ["hex color", /#[0-9a-fA-F]{3,8}\b/],
  ["color function", /\b(rgba?|hsla?|oklch|oklab|lab|lch|color-mix)\(/],
  ["palette class", /\b(?:bg|text|border|fill|stroke|ring|from|to|via)-(?:red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|slate|gray|zinc|neutral|stone)-\d{2,3}\b/],
  ["black or white", /\b(?:bg|text|border|fill|stroke)-(?:white|black)\b/],
  ["arbitrary color", /\b(?:bg|text|border|fill|stroke)-\[[^\]]*\]/],
];

describe("files of the Cluster and Workers pages that fleetTheme does not scan", () => {
  it.each(FILES)("%s writes no color literal", (file) => {
    const source = read(file);
    expect(COLOR_LITERALS.filter(([, pattern]) => pattern.test(source)).map(([label]) => label)).toEqual([]);
  });

  it.each(FILES)("%s has no letter outside English", (file) => {
    expect([...read(file)].filter((char) => char.charCodeAt(0) > 127 && /\p{L}/u.test(char))).toEqual([]);
  });
});

type Tokens = Record<string, string>;
type Rgb = readonly [number, number, number];

const srgbEncode = (linear: number) => {
  const clamped = Math.min(1, Math.max(0, linear));
  return clamped <= 0.0031308 ? 12.92 * clamped : 1.055 * clamped ** (1 / 2.4) - 0.055;
};

const oklchToRgb = (lightness: number, chroma: number, hueDegrees: number): Rgb => {
  const hue = (hueDegrees * Math.PI) / 180;
  const a = chroma * Math.cos(hue);
  const b = chroma * Math.sin(hue);
  const l = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const m = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const s = (lightness - 0.0894841775 * a - 1.291485548 * b) ** 3;
  const linear = [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ];
  return [srgbEncode(linear[0]), srgbEncode(linear[1]), srgbEncode(linear[2])];
};

const parseColor = (value: string): Rgb | null => {
  const hex = /^#([0-9a-fA-F]{6})$/.exec(value);
  if (hex) return [0, 2, 4].map((i) => parseInt(hex[1].slice(i, i + 2), 16) / 255) as unknown as Rgb;
  const oklch = /^oklch\(\s*([\d.]+)(%?)\s+([\d.]+)\s+([\d.]+)(?:deg)?\s*\)$/.exec(value);
  if (oklch) return oklchToRgb(Number(oklch[1]) / (oklch[2] ? 100 : 1), Number(oklch[3]), Number(oklch[4]));
  return null;
};

const tokensOf = (css: string, selector: RegExp): Tokens => {
  const body = [...css.matchAll(selector)].at(-1)?.[1] ?? "";
  return Object.fromEntries([...body.matchAll(/--([\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
};

const css = readFileSync(join(__dirname, "../../app/globals.css"), "utf8");
const THEMES: Record<string, Tokens> = {
  light: tokensOf(css, /(?:^|\n):root\s*\{([^}]*)\}/g),
  dark: tokensOf(css, /(?:^|\n)\.dark\s*\{([^}]*)\}/g),
};

const channel = (v: number) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
const luminance = (rgb: Rgb) => 0.2126 * channel(rgb[0]) + 0.7152 * channel(rgb[1]) + 0.0722 * channel(rgb[2]);
const contrast = (tokens: Tokens, a: string, b: string) => {
  const [x, y] = [a, b].map((name) => parseColor(tokens[name]));
  if (!x || !y) throw new Error(`token ${a} or ${b} is not a color this test reads: ${tokens[a]} / ${tokens[b]}`);
  const [hi, lo] = [luminance(x), luminance(y)].sort((p, q) => q - p);
  return (hi + 0.05) / (lo + 0.05);
};

describe("color helper", () => {
  it("reads hexadecimal and OKLCH values to the same luminance scale", () => {
    expect(luminance(parseColor("#ffffff") as Rgb)).toBeCloseTo(1, 3);
    expect(luminance(parseColor("#000000") as Rgb)).toBeCloseTo(0, 3);
    expect(luminance(parseColor("oklch(1 0 0)") as Rgb)).toBeCloseTo(1, 2);
    expect(luminance(parseColor("oklch(0 0 0)") as Rgb)).toBeCloseTo(0, 2);
    const grey = parseColor("oklch(0.5 0 0)") as Rgb;
    expect(grey[0]).toBeCloseTo(0.389, 2);
  });
});

const SOURCES = ["PauseIndicator.tsx", "ClusterCards.tsx", "ClusterCharts.tsx", "WorkerParts.tsx", "WorkersScreen.tsx", "WorkerDetailScreen.tsx", "WorkerSettingsTab.tsx", "FitStatusBadge.tsx", "AddModelPanel.tsx", "PushBanner.tsx", "../common/ThemeSwitch.tsx", "../common/LanguageBadge.tsx", "../common/LanguageSelector.tsx"];
const TEXT_ON_CARD = ["card-foreground", "foreground", "muted-foreground", "popover-foreground"];
const MARKS_ON_CARD = ["chart-1", "chart-2", "chart-3", "chart-4", "primary", "destructive", "muted-foreground"];
const TEXT_ON_FILL: [string, string][] = [
  ["primary-foreground", "primary"],
  ["popover-foreground", "popover"],
  ["muted-foreground", "muted"],
  ["foreground", "background"],
];
const ALLOWED_TOKENS = new Set([
  ...TEXT_ON_CARD,
  ...MARKS_ON_CARD,
  ...TEXT_ON_FILL.flat(),
  "card",
  "border",
  "ring",
  "secondary",
  "secondary-foreground",
  "chart",
  "accent",
  "accent-foreground",
  "input",
]);

describe("Theme_Tokens used by the new components", () => {
  it("are all covered by the contrast checks below", () => {
    const used = new Set(
      SOURCES.flatMap((file) =>
        [...read(file).matchAll(/\b(?:bg|text|border|fill|stroke|ring)-((?:[a-z]+)(?:-[a-z]+)*)(?:\/\d+)?/g)].map((m) => m[1]),
      ).filter((name) => !/^(base|lg|xl|sm|xs|center|left|right|dashed|dotted|solid|none|2xl|3xl|ellipsis|wrap|nowrap|balance|pretty|clip|transparent|current|inherit)$/.test(name)),
    );
    expect([...used].filter((name) => !ALLOWED_TOKENS.has(name) && !/^(?:\d|\[)/.test(name))).toEqual([]);
  });
});

describe.each(Object.keys(THEMES))("contrast of the Theme_Tokens in the %s theme", (theme) => {
  const tokens = THEMES[theme];
  it("defines every token the components use", () => {
    [...TEXT_ON_CARD, ...MARKS_ON_CARD, "card", "muted", "background", "popover", "primary"].forEach((name) =>
      expect(parseColor(tokens[name] ?? ""), `${theme} ${name}`).not.toBeNull(),
    );
  });
  it.each(TEXT_ON_CARD)("text %s on the card has at least 4.5:1", (name) => {
    expect(contrast(tokens, name, "card")).toBeGreaterThanOrEqual(4.5);
  });
  it.each(MARKS_ON_CARD)("chart mark, dot or bar %s on the card has at least 3:1", (name) => {
    expect(contrast(tokens, name, "card")).toBeGreaterThanOrEqual(3);
  });
  it.each(TEXT_ON_FILL)("text %s on %s has at least 4.5:1", (foreground, fill) => {
    expect(contrast(tokens, foreground, fill)).toBeGreaterThanOrEqual(4.5);
  });
  it.each(["chart-1", "chart-2", "primary"])("bar %s on the muted track has at least 3:1", (name) => {
    expect(contrast(tokens, name, "muted")).toBeGreaterThanOrEqual(3);
  });
});
