import { describe, expect, it } from "vitest";

import { DEFAULT_LANGUAGE } from "./defaultLanguage";
import { englishName, Locales, nativeName, resolveLanguage, supportedLanguages } from "./languages";

const locales: Locales = new Map([["ja", async () => ({})]]);
const withDefault: Locales = new Map([...locales, [DEFAULT_LANGUAGE, async () => ({})]]);

describe("resolveLanguage", () => {
  it("uses the stored language when it has translations", () => {
    expect(resolveLanguage("ja", locales)).toBe("ja");
  });

  it("uses Brazilian Portuguese by default", () => {
    expect(DEFAULT_LANGUAGE).toBe("pt-BR");
  });

  it.each([null, "", "fr", "JA", "ja-JP", "__proto__"])(
    "shows the default language when the stored value is %j and the default has translations",
    (stored) => {
      expect(resolveLanguage(stored, withDefault)).toBe(DEFAULT_LANGUAGE);
    },
  );

  it("shows English when the default language has no translations to load", () => {
    expect(resolveLanguage(null, locales)).toBe("en");
    expect(resolveLanguage("ja", new Map())).toBe("en");
  });

  it("uses English when the administrator chose it", () => {
    expect(resolveLanguage("en", withDefault)).toBe("en");
  });
});

describe("supportedLanguages", () => {
  it("offers the default language first, then English, then the others once", () => {
    expect(supportedLanguages(withDefault)).toEqual([DEFAULT_LANGUAGE, "en", "ja"]);
    expect(supportedLanguages(locales)).toEqual(["en", "ja"]);
    expect(supportedLanguages(new Map())).toEqual(["en"]);
    expect(supportedLanguages(new Map([["en", async () => ({})], [DEFAULT_LANGUAGE, async () => ({})]]))).toEqual([
      DEFAULT_LANGUAGE,
      "en",
    ]);
  });
});

describe("language names", () => {
  it("names a language in itself, starting with a capital letter", () => {
    const spanish = nativeName("es");

    expect(spanish.toLocaleLowerCase("es")).toBe(
      new Intl.DisplayNames(["es"], { type: "language" }).of("es")?.toLocaleLowerCase("es"),
    );
    expect(spanish.charAt(0)).toBe(spanish.charAt(0).toLocaleUpperCase("es"));
  });

  it("names a language in English for the secondary label", () => {
    expect(englishName("ja")).toBe(new Intl.DisplayNames(["en"], { type: "language" }).of("ja"));
    expect(englishName("ja")).not.toBe(nativeName("ja"));
  });
});
