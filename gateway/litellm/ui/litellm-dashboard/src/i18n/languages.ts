import { getLocalStorageItem, removeLocalStorageItem, setLocalStorageItem } from "@/utils/localStorageUtils";
import {
  languageToStore,
  resolveLanguage,
  sanitizeStored,
  type SupportedLanguage,
} from "./resolve";

export type Messages = { readonly [key: string]: string | Messages };
export type Locales = ReadonlyMap<string, () => Promise<Messages>>;
export type LanguageStore = {
  readonly read: () => string | null;
  readonly write: (language: SupportedLanguage | null) => void;
};
export type SystemLanguages = () => readonly string[];

export const LANGUAGE_STORAGE_KEY = "pleiades_language";

export const LOCALES: Locales = new Map([
  ["pt-BR", () => import("./locales/pt-BR.json").then((module) => module.default)],
  ["es-ES", () => import("./locales/es-ES.json").then((module) => module.default)],
  ["zh-CN", () => import("./locales/zh-CN.json").then((module) => module.default)],
]);

export const browserLanguageStore: LanguageStore = {
  read: () => getLocalStorageItem(LANGUAGE_STORAGE_KEY),
  write: (language) =>
    language === null
      ? removeLocalStorageItem(LANGUAGE_STORAGE_KEY)
      : setLocalStorageItem(LANGUAGE_STORAGE_KEY, language),
};

export const browserSystemLanguages: SystemLanguages = () => {
  if (typeof navigator === "undefined") return [];
  if (navigator.languages?.length) return navigator.languages;
  return navigator.language ? [navigator.language] : [];
};

const NATIVE_NAMES: Readonly<Record<SupportedLanguage, string>> = {
  "en-US": "English",
  "pt-BR": "Português (Brasil)",
  "es-ES": "Español",
  "zh-CN": "中文 (简体)",
};

export const nativeName = (language: SupportedLanguage): string => NATIVE_NAMES[language];

export const languageCode = (language: SupportedLanguage): string => language.toUpperCase();

const FLAG_FILES: Readonly<Record<SupportedLanguage, string>> = {
  "en-US": "us",
  "pt-BR": "br",
  "es-ES": "es",
  "zh-CN": "cn",
};

export const flagFile = (language: SupportedLanguage): string => FLAG_FILES[language];

export type LanguageController = {
  readonly get: () => SupportedLanguage;
  readonly select: (language: SupportedLanguage) => void;
  readonly subscribe: (listener: () => void) => () => void;
};

const LEGACY_ENGLISH = "en";

export function createLanguageController(store: LanguageStore, systemList: SystemLanguages): LanguageController {
  const listeners = new Set<() => void>();
  const read = (): SupportedLanguage | null => {
    const raw = store.read();
    const stored = sanitizeStored(raw === LEGACY_ENGLISH ? "en-US" : raw);
    if (raw !== null && stored === null) store.write(null);
    return stored;
  };
  let override = read();
  return {
    get: () => resolveLanguage(systemList(), override),
    select: (language) => {
      const next = languageToStore(language, systemList());
      override = next;
      store.write(next);
      listeners.forEach((listener) => listener());
    },
    subscribe: (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}

let browserController: LanguageController | null = null;

export const getBrowserLanguageController = (): LanguageController => {
  browserController ??= createLanguageController(browserLanguageStore, browserSystemLanguages);
  return browserController;
};
