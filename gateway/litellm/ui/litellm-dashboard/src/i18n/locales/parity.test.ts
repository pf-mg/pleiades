import { readdirSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { LOCALES } from "../languages";
import { SUPPORTED_LANGUAGES } from "../resolve";
import en from "./en.json";
import esES from "./es-ES.json";
import ptBR from "./pt-BR.json";
import zhCN from "./zh-CN.json";

type Tree = { [key: string]: string | Tree };

const leaves = (tree: Tree, prefix = ""): [string, string][] =>
  Object.entries(tree).flatMap(([key, value]) =>
    typeof value === "string" ? [[`${prefix}${key}`, value] as [string, string]] : leaves(value, `${prefix}${key}.`),
  );

const PLURAL_SUFFIX = /_(zero|one|two|few|many|other)$/;
const pluralBase = (key: string) => key.replace(PLURAL_SUFFIX, "");
const markers = (text: string) =>
  JSON.stringify({
    placeholders: [...text.matchAll(/\{\{([^}]+)\}\}/g)].map((match) => match[1].trim()).sort(),
    tags: [...text.matchAll(/<\/?[\w-]+[^>]*>/g)].map((match) => match[0]).sort(),
    references: [...text.matchAll(/\$t\(([^)]+)\)/g)].map((match) => match[1]).sort(),
  });

const english = new Map(leaves(en));
const englishPluralBases = new Set([...english.keys()].filter((key) => PLURAL_SUFFIX.test(key)).map(pluralBase));
const TRANSLATIONS: readonly (readonly [string, Tree])[] = [
  ["pt-BR", ptBR],
  ["es-ES", esES],
  ["zh-CN", zhCN],
];

describe("locale parity", () => {
  it.each(TRANSLATIONS)("%s has every key of en-US", (_language, locale) => {
    const keys = new Set(leaves(locale).map(([key]) => key));
    expect([...english.keys()].filter((key) => !keys.has(key))).toEqual([]);
  });

  it.each(TRANSLATIONS)("%s has no key that en-US lacks, except extra plural forms of a plural key", (_language, locale) => {
    const extra = leaves(locale)
      .map(([key]) => key)
      .filter((key) => !english.has(key))
      .filter((key) => !(PLURAL_SUFFIX.test(key) && englishPluralBases.has(pluralBase(key))));
    expect(extra).toEqual([]);
  });

  it.each(TRANSLATIONS)("%s keeps the placeholders, tags and references of every en-US text", (_language, locale) => {
    const changed = leaves(locale)
      .filter(([key, text]) => english.has(key) && markers(text) !== markers(english.get(key) ?? ""))
      .map(([key]) => key);
    expect(changed).toEqual([]);
  });

  it.each(TRANSLATIONS)("%s has no empty text", (_language, locale) => {
    expect(leaves(locale).filter(([, text]) => text.trim() === "").map(([key]) => key)).toEqual([]);
  });

  it.each(TRANSLATIONS)("%s keeps every en-US plural pair", (_language, locale) => {
    const keys = new Set(leaves(locale).map(([key]) => key));
    const plural = [...english.keys()].filter((key) => /_(one|other)$/.test(key));
    expect(plural.length).toBeGreaterThan(0);
    expect(plural.filter((key) => !keys.has(key))).toEqual([]);
  });
});

describe("locale files", () => {
  it("holds exactly the four supported languages, with English in en.json", () => {
    const files = readdirSync(__dirname)
      .filter((name) => name.endsWith(".json"))
      .sort();
    expect(files).toEqual(["en.json", "es-ES.json", "pt-BR.json", "zh-CN.json"]);
  });

  it("registers a loader for every supported language except the bundled English", () => {
    expect([...LOCALES.keys()].sort()).toEqual(SUPPORTED_LANGUAGES.filter((language) => language !== "en-US").sort());
  });
});
