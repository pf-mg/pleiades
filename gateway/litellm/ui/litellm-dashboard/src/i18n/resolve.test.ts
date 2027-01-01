import { describe, expect, it } from "vitest";
import {
  FALLBACK_LANGUAGE,
  languageToStore,
  matchTag,
  resolveLanguage,
  resolveTheme,
  SUPPORTED_LANGUAGES,
  themeToStore,
  type SupportedLanguage,
  type Theme,
} from "./resolve";

const CASES = 200;

const seeded = (seed: number) => {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
};

const pick = <T,>(random: () => number, items: readonly T[]): T => items[Math.floor(random() * items.length)];

const SUBTAGS = ["en", "pt", "es", "zh", "ja", "fr", "de", "ru", "xx", "EN", "Pt", "ZH", "", "e", "toolong", "1a", "__proto__"];
const SUFFIXES = ["", "-US", "-GB", "-BR", "-PT", "-ES", "-MX", "-CN", "-TW", "-Hant", "_BR", "-x-private"];
const STORED = [null, undefined, "", "en", "ja", "en-US", "pt-BR", "es-ES", "zh-CN", "EN-US", "pt-br", "system", "__proto__", "zh-TW"];

const tagOf = (random: () => number) => pick(random, SUBTAGS) + pick(random, SUFFIXES);
const listOf = (random: () => number) => Array.from({ length: Math.floor(random() * 6) }, () => tagOf(random));

const REFERENCE: Record<string, SupportedLanguage> = { en: "en-US", pt: "pt-BR", es: "es-ES", zh: "zh-CN" };
const referenceMatch = (tag: string): SupportedLanguage | null => {
  const subtag = tag.split(/[-_]/)[0].toLowerCase();
  return Object.prototype.hasOwnProperty.call(REFERENCE, subtag) ? REFERENCE[subtag] : null;
};
const referenceSystem = (list: readonly string[]): SupportedLanguage =>
  list.map(referenceMatch).find((match) => match !== null) ?? "en-US";

describe("matchTag", () => {
  it.each([
    ["pt-PT", "pt-BR"],
    ["en-GB", "en-US"],
    ["es-MX", "es-ES"],
    ["zh-TW", "zh-CN"],
    ["zh-Hant", "zh-CN"],
  ])("maps %s to %s by its language subtag", (tag, expected) => {
    expect(matchTag(tag)).toBe(expected);
  });

  it.each(["", "ja-JP", "-US", "12", "toolong-US"])("returns null for %j", (tag) => {
    expect(matchTag(tag)).toBeNull();
  });
});

describe("Feature: language-theme-standardization, Property 2: Language resolution", () => {
  it("resolves to a valid stored value, else the first matching tag, else en-US, over 200 generated cases", () => {
    const random = seeded(2);
    for (let index = 0; index < CASES; index += 1) {
      const list = listOf(random);
      const stored = pick(random, STORED);
      const result = resolveLanguage(list, stored);
      const expected =
        typeof stored === "string" && (SUPPORTED_LANGUAGES as readonly string[]).includes(stored)
          ? stored
          : referenceSystem(list);
      expect(result, JSON.stringify({ list, stored })).toBe(expected);
      expect(SUPPORTED_LANGUAGES).toContain(result);
    }
  });

  it("uses en-US when no tag matches", () => {
    expect(resolveLanguage(["ja-JP", "fr"], null)).toBe(FALLBACK_LANGUAGE);
    expect(resolveLanguage([], undefined)).toBe(FALLBACK_LANGUAGE);
  });
});

describe("Feature: language-theme-standardization, Property 3: A language selection stores only a difference", () => {
  it("stores the selection only when it differs from the system language, over 200 generated cases", () => {
    const random = seeded(3);
    for (let index = 0; index < CASES; index += 1) {
      const list = listOf(random);
      const selected = pick(random, SUPPORTED_LANGUAGES);
      const stored = languageToStore(selected, list);
      expect(stored, JSON.stringify({ list, selected })).toBe(selected === referenceSystem(list) ? null : selected);
      expect(resolveLanguage(list, stored)).toBe(selected);
    }
  });
});

describe("Feature: language-theme-standardization, Property 4: Theme resolution", () => {
  it("uses a stored light or dark, otherwise the system theme, over 200 generated cases", () => {
    const random = seeded(4);
    const values = ["light", "dark", "system", "", "Dark", "auto", null, undefined];
    for (let index = 0; index < CASES; index += 1) {
      const system: Theme = pick(random, ["light", "dark"] as const);
      const stored = pick(random, values);
      const expected = stored === "light" || stored === "dark" ? stored : system;
      expect(resolveTheme(system, stored), JSON.stringify({ system, stored })).toBe(expected);
    }
  });
});

describe("Feature: language-theme-standardization, Property 5: A theme selection stores only a difference", () => {
  it("stores the selection only when it differs from the system theme, over 200 generated cases", () => {
    const random = seeded(5);
    for (let index = 0; index < CASES; index += 1) {
      const system: Theme = pick(random, ["light", "dark"] as const);
      const selected: Theme = pick(random, ["light", "dark"] as const);
      const stored = themeToStore(selected, system);
      expect(stored).toBe(selected === system ? null : selected);
      expect(resolveTheme(system, stored)).toBe(selected);
    }
  });
});
