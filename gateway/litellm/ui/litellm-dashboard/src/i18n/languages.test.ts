import { describe, expect, it, vi } from "vitest";
import {
  createLanguageController,
  flagFile,
  languageCode,
  LOCALES,
  nativeName,
  type LanguageStore,
} from "./languages";
import { SUPPORTED_LANGUAGES } from "./resolve";

const memoryStore = (initial: string | null): LanguageStore & { value: () => string | null } => {
  let value = initial;
  return {
    read: () => value,
    write: (language) => {
      value = language;
    },
    value: () => value,
  };
};

describe("language controller", () => {
  it("follows the system language and stores nothing when the user has not chosen", () => {
    const store = memoryStore(null);
    const controller = createLanguageController(store, () => ["es-MX", "en-US"]);
    expect(controller.get()).toBe("es-ES");
    expect(store.value()).toBeNull();
  });

  it("falls back to English when the system language is not supported", () => {
    expect(createLanguageController(memoryStore(null), () => ["ja-JP"]).get()).toBe("en-US");
    expect(createLanguageController(memoryStore(null), () => []).get()).toBe("en-US");
  });

  it("stores only a difference from the system language and notifies listeners", () => {
    const store = memoryStore(null);
    const controller = createLanguageController(store, () => ["pt-BR"]);
    const listener = vi.fn();
    controller.subscribe(listener);
    controller.select("zh-CN");
    expect(store.value()).toBe("zh-CN");
    expect(controller.get()).toBe("zh-CN");
    controller.select("pt-BR");
    expect(store.value()).toBeNull();
    expect(controller.get()).toBe("pt-BR");
    expect(listener).toHaveBeenCalledTimes(2);
  });

  it("drops a stored value that is not supported and uses the system language", () => {
    const store = memoryStore("ja");
    const controller = createLanguageController(store, () => ["pt-PT"]);
    expect(controller.get()).toBe("pt-BR");
    expect(store.value()).toBeNull();
  });

  it("keeps a stored override whatever the system says", () => {
    expect(createLanguageController(memoryStore("zh-CN"), () => ["en-GB"]).get()).toBe("zh-CN");
  });

  it("migrates the old stored English code", () => {
    expect(createLanguageController(memoryStore("en"), () => ["pt-BR"]).get()).toBe("en-US");
  });
});

describe("language registry", () => {
  it("loads every supported language except the English fallback bundled in the page", () => {
    expect([...LOCALES.keys()]).toEqual(SUPPORTED_LANGUAGES.filter((language) => language !== "en-US"));
  });

  it("names each language in itself and gives it a code and a flag file", () => {
    expect(SUPPORTED_LANGUAGES.map(nativeName)).toEqual(["English", "Português (Brasil)", "Español", "中文 (简体)"]);
    expect(SUPPORTED_LANGUAGES.map(languageCode)).toEqual(["EN-US", "PT-BR", "ES-ES", "ZH-CN"]);
    expect(SUPPORTED_LANGUAGES.map(flagFile)).toEqual(["us", "br", "es", "cn"]);
  });
});
