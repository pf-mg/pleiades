import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { nativeName } from "@/i18n/languages";
import { SUPPORTED_LANGUAGES } from "@/i18n/resolve";
import LanguageField from "./LanguageField";

const select = vi.hoisted(() => vi.fn());

vi.mock("@/i18n/I18nProvider", () => ({
  useLanguage: () => ({ language: "pt-BR", select }),
}));

beforeEach(() => select.mockClear());

describe("LanguageField", () => {
  it("shows the current language by its own name", () => {
    render(<LanguageField />);
    expect(screen.getByRole("combobox", { name: /Language/ })).toHaveTextContent(nativeName("pt-BR"));
  });

  it("lists exactly the four supported languages by their own names", async () => {
    render(<LanguageField />);
    await userEvent.click(screen.getByRole("combobox", { name: /Language/ }));
    const options = await screen.findAllByRole("option");
    expect(options.map((option) => option.textContent)).toEqual(SUPPORTED_LANGUAGES.map(nativeName));
  });

  it("links the fallback note to where translations live", () => {
    render(<LanguageField />);
    expect(screen.getByRole("link", { name: "Help translate" })).toHaveAttribute(
      "href",
      expect.stringMatching(/\/documentation#translations$/),
    );
  });

  it("selects another language", async () => {
    render(<LanguageField />);
    await userEvent.click(screen.getByRole("combobox", { name: /Language/ }));
    await userEvent.click(await screen.findByRole("option", { name: nativeName("zh-CN") }));
    expect(select).toHaveBeenCalledWith("zh-CN");
  });

  it("does nothing when the current language is picked again", async () => {
    render(<LanguageField />);
    await userEvent.click(screen.getByRole("combobox", { name: /Language/ }));
    await userEvent.click(await screen.findByRole("option", { name: nativeName("pt-BR") }));
    expect(select).not.toHaveBeenCalled();
  });
});
