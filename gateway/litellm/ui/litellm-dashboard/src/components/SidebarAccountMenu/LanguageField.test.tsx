import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { DEFAULT_LANGUAGE } from "@/i18n/defaultLanguage";
import { englishName, Locales, LOCALES, nativeName } from "@/i18n/languages";
import LanguageField from "./LanguageField";

const locales: Locales = new Map([[DEFAULT_LANGUAGE, async () => ({})]]);

const renderField = (fieldLocales: Locales) => {
  const store = { read: () => null, write: vi.fn() };
  const reload = vi.fn();
  const view = render(<LanguageField locales={fieldLocales} store={store} reload={reload} />);
  return { ...view, store, reload };
};

describe("LanguageField", () => {
  it("stays hidden while the default language is the only one", () => {
    const { container } = renderField(new Map());
    expect(container).toBeEmptyDOMElement();
  });

  it("lists each language by its own name with the English name beside it", async () => {
    renderField(locales);
    expect(screen.getByRole("combobox", { name: /Language/ })).toHaveTextContent(nativeName("en"));
    await userEvent.click(screen.getByRole("combobox", { name: /Language/ }));
    await screen.findAllByRole("option");
    expect(screen.getByRole("option", { name: (name) => name.startsWith(nativeName(DEFAULT_LANGUAGE)) })).toHaveTextContent(englishName(DEFAULT_LANGUAGE));
    expect(screen.getByRole("option", { name: "English" })).toBeInTheDocument();
  });

  it("lists exactly English and Portuguese (pt-BR) with the languages of the Panel", async () => {
    renderField(LOCALES);
    await userEvent.click(screen.getByRole("combobox", { name: /Language/ }));
    const options = await screen.findAllByRole("option");
    expect(options).toHaveLength(2);
    expect(options[0]).toHaveTextContent(nativeName("pt-BR"));
    expect(options[1]).toHaveTextContent("English");
  });

  it("links the fallback note to where translations live", () => {
    renderField(locales);
    expect(screen.getByRole("link", { name: "Help translate" })).toHaveAttribute(
      "href",
      expect.stringMatching(/\/documentation#translations$/),
    );
  });

  it("saves the chosen language and reloads the page", async () => {
    const { store, reload } = renderField(locales);
    await userEvent.click(screen.getByRole("combobox", { name: /Language/ }));
    await userEvent.click(await screen.findByRole("option", { name: (name) => name.startsWith(nativeName(DEFAULT_LANGUAGE)) }));
    expect(store.write).toHaveBeenCalledWith(DEFAULT_LANGUAGE);
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("does nothing when the current language is picked again", async () => {
    const { store, reload } = renderField(locales);
    await userEvent.click(screen.getByRole("combobox", { name: /Language/ }));
    await userEvent.click(await screen.findByRole("option", { name: nativeName("en") }));
    expect(store.write).not.toHaveBeenCalled();
    expect(reload).not.toHaveBeenCalled();
  });
});
