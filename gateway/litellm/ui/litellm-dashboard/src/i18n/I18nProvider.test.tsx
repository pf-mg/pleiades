import { act, render, screen } from "@testing-library/react";
import i18next, { type InitOptions } from "i18next";
import { I18nextProvider, initReactI18next, useTranslation } from "react-i18next";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LanguageGate, useLanguage } from "./I18nProvider";
import { createLanguageController, Locales, Messages } from "./languages";
import en from "./locales/en.json";

const PORTUGUESE_LOGOUT = "Sair";
const portuguese: Messages = { shell: { sidebarAccountMenu: { logout: PORTUGUESE_LOGOUT } } };
const options: InitOptions = {
  lng: "en-US",
  fallbackLng: "en-US",
  interpolation: { escapeValue: false },
  resources: { "en-US": { translation: en } },
  initAsync: false,
};
const createI18n = () => {
  const instance = i18next.createInstance();
  void instance.use(initReactI18next).init(options);
  return instance;
};
const controllerFor = (stored: string | null, system: readonly string[] = ["en-US"]) => {
  const write = vi.fn();
  return { write, controller: createLanguageController({ read: () => stored, write }, () => system) };
};

function Labels() {
  const { t } = useTranslation();
  const { language, select } = useLanguage();
  return (
    <>
      <p data-testid="logout">{t("shell.sidebarAccountMenu.logout")}</p>
      <p data-testid="change-password">{t("shell.sidebarAccountMenu.changePassword")}</p>
      <p data-testid="language">{language}</p>
      <button onClick={() => select("en-US")}>english</button>
    </>
  );
}

const renderGate = (locales: Locales, controller: ReturnType<typeof controllerFor>["controller"]) => {
  const instance = createI18n();
  render(
    <I18nextProvider i18n={instance}>
      <LanguageGate i18n={instance} locales={locales} controller={controller}>
        <Labels />
      </LanguageGate>
    </I18nextProvider>,
  );
  return instance;
};

afterEach(() => {
  document.documentElement.lang = "en";
  vi.restoreAllMocks();
});

describe("LanguageGate", () => {
  it("shows the stored language, with English for strings it hasn't translated", async () => {
    renderGate(new Map([["pt-BR", async () => portuguese]]), controllerFor("pt-BR").controller);
    expect(await screen.findByText(PORTUGUESE_LOGOUT)).toBeInTheDocument();
    expect(screen.getByTestId("change-password")).toHaveTextContent(en.shell.sidebarAccountMenu.changePassword);
    expect(document.documentElement.lang).toBe("pt-BR");
  });

  it("uses the system language when nothing is stored and writes nothing", async () => {
    const { write, controller } = controllerFor(null, ["pt-PT"]);
    renderGate(new Map([["pt-BR", async () => portuguese]]), controller);
    expect(await screen.findByText(PORTUGUESE_LOGOUT)).toBeInTheDocument();
    expect(write).not.toHaveBeenCalled();
  });

  it("shows English without loading anything when English is the language", async () => {
    renderGate(new Map(), controllerFor(null).controller);
    expect(await screen.findByTestId("logout")).toHaveTextContent(en.shell.sidebarAccountMenu.logout);
    expect(document.documentElement.lang).toBe("en-US");
  });

  it("falls back to English when the translations fail to load", async () => {
    vi.spyOn(console, "warn").mockImplementation(() => undefined);
    renderGate(new Map([["pt-BR", () => Promise.reject(new Error("offline"))]]), controllerFor("pt-BR").controller);
    expect(await screen.findByTestId("logout")).toHaveTextContent(en.shell.sidebarAccountMenu.logout);
    expect(document.documentElement.lang).toBe("en-US");
  });

  it("applies a selection at once and shows the latest language when an earlier one loads late", async () => {
    let finishPortuguese: (messages: Messages) => void = () => undefined;
    const slow = new Promise<Messages>((resolve) => {
      finishPortuguese = resolve;
    });
    const { controller } = controllerFor("pt-BR");
    const instance = renderGate(new Map([["pt-BR", () => slow]]), controller);
    act(() => controller.select("en-US"));
    await act(async () => finishPortuguese(portuguese));
    expect(await screen.findByTestId("logout")).toHaveTextContent(en.shell.sidebarAccountMenu.logout);
    expect(instance.language).toBe("en-US");
    expect(document.documentElement.lang).toBe("en-US");
  });
});
