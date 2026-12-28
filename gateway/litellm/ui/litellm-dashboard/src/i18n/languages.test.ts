import { describe, expect, it } from "vitest";
import { DEFAULT_LANGUAGE } from "./defaultLanguage";
import { englishName, LOCALES, Locales, nativeName, resolveLanguage, supportedLanguages } from "./languages";
const withDefault: Locales = new Map([[DEFAULT_LANGUAGE, async () => ({})]]);
describe("resolveLanguage", () => {
  it("uses the stored language when it has translations", () => {
    expect(resolveLanguage("pt-BR", withDefault)).toBe("pt-BR");
  });
  it("uses Brazilian Portuguese by default", () => {
    expect(DEFAULT_LANGUAGE).toBe("pt-BR");
  });
  it.each([null, "", "fr", "PT-BR", "pt-PT", "__proto__"])(
    "shows the default language when the stored value is %j and the default has translations",
    (stored) => {
      expect(resolveLanguage(stored, withDefault)).toBe(DEFAULT_LANGUAGE);
    },
  );
  it("shows English when the default language has no translations to load", () => {
    expect(resolveLanguage(null, new Map())).toBe("en");
    expect(resolveLanguage("pt-BR", new Map())).toBe("en");
  });
  it("uses English when the administrator chose it", () => {
    expect(resolveLanguage("en", withDefault)).toBe("en");
  });
});
describe("supportedLanguages", () => {
  it("offers the default language first, then English, once each", () => {
    expect(supportedLanguages(withDefault)).toEqual([DEFAULT_LANGUAGE, "en"]);
    expect(supportedLanguages(new Map())).toEqual(["en"]);
    expect(supportedLanguages(new Map([["en", async () => ({})], [DEFAULT_LANGUAGE, async () => ({})]]))).toEqual([
      DEFAULT_LANGUAGE,
      "en",
    ]);
  });
  it("offers exactly Portuguese (pt-BR) and English with the registry of the Panel", () => {
    expect([...LOCALES.keys()]).toEqual(["pt-BR"]);
    expect(supportedLanguages(LOCALES)).toEqual(["pt-BR", "en"]);
  });
});
describe("language names", () => {
  it("names a language in itself, starting with a capital letter", () => {
    const portuguese = nativeName("pt-BR");
    expect(portuguese.toLocaleLowerCase("pt-BR")).toBe(
      new Intl.DisplayNames(["pt-BR"], { type: "language" }).of("pt-BR")?.toLocaleLowerCase("pt-BR"),
    );
    expect(portuguese.charAt(0)).toBe(portuguese.charAt(0).toLocaleUpperCase("pt-BR"));
  });
  it("names a language in English for the secondary label", () => {
    expect(englishName("pt-BR")).toBe(new Intl.DisplayNames(["en"], { type: "language" }).of("pt-BR"));
    expect(englishName("pt-BR")).not.toBe(nativeName("pt-BR"));
  });
});
