"use client";

import type { i18n as I18n } from "i18next";
import { createContext, useContext, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { I18nextProvider } from "react-i18next";
import LoadingScreen from "@/components/common_components/LoadingScreen";
import i18n from "./i18n";
import { FALLBACK_LANGUAGE } from "./defaultLanguage";
import { getBrowserLanguageController, type LanguageController, type Locales, LOCALES } from "./languages";
import type { SupportedLanguage } from "./resolve";

type LanguageContextValue = {
  readonly language: SupportedLanguage;
  readonly select: (language: SupportedLanguage) => void;
};

const LanguageContext = createContext<LanguageContextValue>({ language: FALLBACK_LANGUAGE, select: () => undefined });

export const useLanguage = (): LanguageContextValue => useContext(LanguageContext);

type LanguageGateProps = {
  i18n: I18n;
  locales: Locales;
  controller: LanguageController;
  children: React.ReactNode;
};

export function LanguageGate({ i18n, locales, controller, children }: LanguageGateProps) {
  const language = useSyncExternalStore(controller.subscribe, controller.get, () => FALLBACK_LANGUAGE);
  const [ready, setReady] = useState(false);
  const value = useMemo(() => ({ language, select: controller.select }), [language, controller]);

  useEffect(() => {
    let current = true;
    const load = locales.get(language);
    (load ? load() : Promise.resolve(null))
      .then(async (messages) => {
        if (!current) return;
        if (messages) i18n.addResourceBundle(language, "translation", messages);
        await i18n.changeLanguage(language);
        if (current) document.documentElement.lang = language;
      })
      .catch(async (error: unknown) => {
        console.warn(`Couldn't load the "${language}" translations`, error);
        await i18n.changeLanguage(FALLBACK_LANGUAGE);
        if (current) document.documentElement.lang = FALLBACK_LANGUAGE;
      })
      .finally(() => {
        if (current) setReady(true);
      });
    return () => {
      current = false;
    };
  }, [i18n, language, locales]);

  return <LanguageContext.Provider value={value}>{ready ? children : <LoadingScreen />}</LanguageContext.Provider>;
}

export default function I18nProvider({ children }: { children: React.ReactNode }) {
  return (
    <I18nextProvider i18n={i18n}>
      <LanguageGate i18n={i18n} locales={LOCALES} controller={getBrowserLanguageController()}>
        {children}
      </LanguageGate>
    </I18nextProvider>
  );
}
