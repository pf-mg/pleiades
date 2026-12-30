import i18n, { type InitOptions } from "i18next";
import { initReactI18next } from "react-i18next";

import { FALLBACK_LANGUAGE } from "./resolve";
import { registerFormats } from "./formats";
import en from "./locales/en.json";

declare module "i18next" {
  interface CustomTypeOptions {
    defaultNS: "translation";
    resources: { translation: typeof en };
  }
}

const options: InitOptions = {
  lng: FALLBACK_LANGUAGE,
  fallbackLng: FALLBACK_LANGUAGE,
  interpolation: { escapeValue: false },
  resources: { [FALLBACK_LANGUAGE]: { translation: en } },
  initAsync: false,
};

void i18n.use(initReactI18next).init(options);

if (i18n.services.formatter) registerFormats(i18n.services.formatter);

export default i18n;
