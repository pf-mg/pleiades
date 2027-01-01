export const SUPPORTED_LANGUAGES = ["en-US", "pt-BR", "es-ES", "zh-CN"] as const;
export type SupportedLanguage = (typeof SUPPORTED_LANGUAGES)[number];
export const FALLBACK_LANGUAGE: SupportedLanguage = "en-US";

const BY_SUBTAG: Readonly<Record<string, SupportedLanguage>> = {
  en: "en-US",
  pt: "pt-BR",
  es: "es-ES",
  zh: "zh-CN",
};

const isSupported = (value: string): value is SupportedLanguage =>
  (SUPPORTED_LANGUAGES as readonly string[]).includes(value);

export function matchTag(tag: string): SupportedLanguage | null {
  if (typeof tag !== "string") return null;
  const subtag = tag.trim().split(/[-_]/, 1)[0].toLowerCase();
  if (!/^[a-z]{2,3}$/.test(subtag)) return null;
  return Object.hasOwn(BY_SUBTAG, subtag) ? BY_SUBTAG[subtag] : null;
}

export function systemLanguage(systemList: readonly string[]): SupportedLanguage {
  for (const tag of systemList) {
    const match = matchTag(tag);
    if (match !== null) return match;
  }
  return FALLBACK_LANGUAGE;
}

export function sanitizeStored(stored: string | null | undefined): SupportedLanguage | null {
  return typeof stored === "string" && isSupported(stored) ? stored : null;
}

export function resolveLanguage(systemList: readonly string[], stored: string | null | undefined): SupportedLanguage {
  return sanitizeStored(stored) ?? systemLanguage(systemList);
}

export function languageToStore(selected: SupportedLanguage, systemList: readonly string[]): SupportedLanguage | null {
  return selected === systemLanguage(systemList) ? null : selected;
}

export type Theme = "light" | "dark";

export function sanitizeTheme(stored: string | null | undefined): Theme | null {
  return stored === "light" || stored === "dark" ? stored : null;
}

export function resolveTheme(system: Theme, stored: string | null | undefined): Theme {
  return sanitizeTheme(stored) ?? system;
}

export function themeToStore(selected: Theme, system: Theme): Theme | null {
  return selected === system ? null : selected;
}
