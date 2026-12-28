import { act, render, screen } from "@testing-library/react";
import i18next, { type InitOptions } from "i18next";
import { useState } from "react";
import { I18nextProvider, initReactI18next, useTranslation } from "react-i18next";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DEFAULT_LANGUAGE } from "./defaultLanguage";
import { LanguageGate } from "./I18nProvider";
import { Locales, Messages } from "./languages";
import en from "./locales/en.json";

const PORTUGUESE_LOGOUT = "Sair";
const translated: Messages = { shell: { sidebarAccountMenu: { logout: PORTUGUESE_LOGOUT } } };

const options: InitOptions = {
  lng: "en",
  fallbackLng: "en",
  interpolation: { escapeValue: false },
  resources: { en: { translation: en } },
  initAsync: false,
};

const createI18n = () => {
  const instance = i18next.createInstance();
  void instance.use(initReactI18next).init(options);
  return instance;
};

function AccountMenuLabels() {
  const { t, i18n } = useTranslation();
  const [labelReadOnce] = useState(() => i18n.t("shell.sidebarAccountMenu.logout"));
  return (
    <>
      <p data-testid="logout">{t("shell.sidebarAccountMenu.logout")}</p>
      <p data-testid="logout-read-once">{labelReadOnce}</p>
      <p data-testid="change-password">{t("shell.sidebarAccountMenu.changePassword")}</p>
    </>
  );
}

const renderGate = (stored: string | null, locales: Locales) => {
  const instance = createI18n();
  render(
    <I18nextProvider i18n={instance}>
      <LanguageGate i18n={instance} locales={locales} store={{ read: () => stored, write: vi.fn() }}>
        <AccountMenuLabels />
      </LanguageGate>
    </I18nextProvider>,
  );
};

afterEach(() => {
  document.documentElement.lang = "en";
  vi.restoreAllMocks();
});

describe("LanguageGate", () => {
  it("shows the stored language, with English for strings it hasn't translated", async () => {
    renderGate(DEFAULT_LANGUAGE, new Map([[DEFAULT_LANGUAGE, async () => translated]]));

    expect(await screen.findByTestId("logout")).toHaveTextContent(PORTUGUESE_LOGOUT);
    expect(screen.getByTestId("logout-read-once")).toHaveTextContent(PORTUGUESE_LOGOUT);
    expect(screen.getByTestId("change-password")).toHaveTextContent(en.shell.sidebarAccountMenu.changePassword);
    expect(document.documentElement.lang).toBe(DEFAULT_LANGUAGE);
  });

  it.each([null, "en", DEFAULT_LANGUAGE])("shows English when no language has translations to load and the stored value is %j", (stored) => {
    renderGate(stored, new Map());
    expect(screen.getByTestId("logout")).toHaveTextContent(en.shell.sidebarAccountMenu.logout);
    expect(document.documentElement.lang).toBe("en");
  });

  it("shows the default language when nothing is stored and keeps the stored value untouched", async () => {
    const write = vi.fn();
    const instance = createI18n();
    const portuguese: Messages = { shell: { sidebarAccountMenu: { logout: "Sair" } } };
    render(
      <I18nextProvider i18n={instance}>
        <LanguageGate
          i18n={instance}
          locales={new Map([[DEFAULT_LANGUAGE, async () => portuguese]])}
          store={{ read: () => null, write }}
        >
          <AccountMenuLabels />
        </LanguageGate>
      </I18nextProvider>,
    );

    expect(await screen.findByTestId("logout")).toHaveTextContent("Sair");
    expect(screen.getByTestId("change-password")).toHaveTextContent(en.shell.sidebarAccountMenu.changePassword);
    expect(document.documentElement.lang).toBe(DEFAULT_LANGUAGE);
    expect(write).not.toHaveBeenCalled();
  });

  it("falls back to English when the translations fail to load", async () => {
    vi.spyOn(console, "warn").mockImplementation(() => undefined);
    renderGate(DEFAULT_LANGUAGE, new Map([[DEFAULT_LANGUAGE, () => Promise.reject(new Error("offline"))]]));

    expect(await screen.findByTestId("logout")).toHaveTextContent(en.shell.sidebarAccountMenu.logout);
    expect(document.documentElement.lang).toBe("en");
  });

  it("shows the latest language when an earlier one finishes loading after it", async () => {
    let finishPortuguese: (messages: Messages) => void = () => undefined;
    const portuguese = new Promise<Messages>((resolve) => {
      finishPortuguese = resolve;
    });
    const locales: Locales = new Map([[DEFAULT_LANGUAGE, () => portuguese]]);
    const instance = createI18n();
    const gate = (stored: string) => (
      <I18nextProvider i18n={instance}>
        <LanguageGate i18n={instance} locales={locales} store={{ read: () => stored, write: vi.fn() }}>
          <AccountMenuLabels />
        </LanguageGate>
      </I18nextProvider>
    );
    const view = render(gate(DEFAULT_LANGUAGE));
    view.rerender(gate("en"));
    await act(async () => finishPortuguese({ shell: { sidebarAccountMenu: { logout: "Sair" } } }));

    expect(await screen.findByTestId("logout")).toHaveTextContent(en.shell.sidebarAccountMenu.logout);
    expect(instance.language).toBe("en");
    expect(document.documentElement.lang).toBe("en");
  });
});
