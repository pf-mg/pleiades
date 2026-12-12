import i18next from "i18next";
import { describe, expect, it } from "vitest";

import { DEFAULT_LANGUAGE } from "../defaultLanguage";
import { registerFormats } from "../formats";
import { LOCALES, resolveLanguage, supportedLanguages, type Messages } from "../languages";
import en from "./en.json";
import ptBR from "./pt-BR.json";

function entries(messages: Messages, prefix = ""): readonly (readonly [string, string])[] {
  return Object.entries(messages).flatMap(([key, value]) => {
    const fullKey = prefix ? `${prefix}.${key}` : key;
    return typeof value === "string" ? [[fullKey, value] as const] : entries(value, fullKey);
  });
}

const markers = (value: string) => ({
  placeholders: [...value.matchAll(/\{\{([^}]+)\}\}/g)].map((match) => match[1]).sort(),
  tags: [...value.matchAll(/<\/?[\w-]+[^>]*>/g)].map((match) => match[0]).sort(),
  references: [...value.matchAll(/\$t\(([^)]+)\)/g)].map((match) => match[1]).sort(),
});

const pluralBase = (key: string) => key.replace(/_(zero|one|two|few|many|other)$/, "");

describe("pt-BR locale", () => {
  it("is the default language and English is the second one", () => {
    expect(DEFAULT_LANGUAGE).toBe("pt-BR");
    expect(supportedLanguages(LOCALES)).toEqual(["pt-BR", "en"]);
    expect(resolveLanguage(null, LOCALES)).toBe("pt-BR");
    expect(resolveLanguage("en", LOCALES)).toBe("en");
  });

  it("only translates English keys and keeps their placeholders, rich-text tags and references", () => {
    const english = new Map(entries(en));
    const englishBases = new Set([...english.keys()].map(pluralBase));
    const incompatible = entries(ptBR).filter(([key, value]) => {
      const source = english.get(key);
      if (source === undefined) return !englishBases.has(pluralBase(key)) || value.trim() === "";
      return value.trim() === "" || JSON.stringify(markers(value)) !== JSON.stringify(markers(source));
    });

    expect(entries(ptBR).length).toBeGreaterThan(0);
    expect(incompatible).toEqual([]);
  });

  it("covers the screens an administrator sees first: navigation, sign-in, home and the account menu", () => {
    const translated = new Set(entries(ptBR).map(([key]) => key));
    const required = entries(en)
      .map(([key]) => key)
      .filter((key) => /^(shell\.nav\.|shell\.sidebarAccountMenu\.|login\.form\.|about\.|home\.page\.title)/.test(key))
      .filter((key) => !key.endsWith("telemetry"));

    expect(required.filter((key) => !translated.has(key))).toEqual([]);
  });

  it("loads through the registry and falls back to English for the texts it does not translate", async () => {
    const load = LOCALES.get("pt-BR");
    if (!load) throw new Error("pt-BR is not registered in LOCALES");
    const instance = i18next.createInstance();
    await instance.init({
      lng: "pt-BR",
      fallbackLng: "en",
      resources: { en: { translation: en }, "pt-BR": { translation: await load() } },
      interpolation: { escapeValue: false },
    });
    const formatter = instance.services.formatter;
    if (!formatter) throw new Error("i18next formatter is not initialized");
    registerFormats(formatter);

    expect(instance.t("shell.sidebarAccountMenu.logout")).toBe("Sair");
    expect(instance.t("shell.nav.items.virtualKeys")).toBe("Chaves virtuais");
    expect(instance.t("shell.sidebarAccountMenu.triggerLabel", { role: "admin", identity: "ana" })).toContain("ana");
    expect(instance.t("shell.deploymentHealth.activeWarnings", { count: 3 })).toBe("3 avisos ativos");
    expect(instance.t("vectorStores.table.files.count", { count: 2 })).toBe(
      instance.t("vectorStores.table.files.count", { count: 2, lng: "en" }),
    );
  });

  it("does not carry the upstream product name", () => {
    expect(entries(ptBR).filter(([, value]) => /litellm/i.test(value))).toEqual([]);
  });
});
