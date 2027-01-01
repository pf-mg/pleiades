import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { languageCode, nativeName } from "@/i18n/languages";
import { SUPPORTED_LANGUAGES } from "@/i18n/resolve";
import LanguageBadge from "./LanguageBadge";
import LanguageSelector from "./LanguageSelector";

describe("LanguageBadge", () => {
  it.each(SUPPORTED_LANGUAGES)("shows the code and a decorative flag image for %s", (language) => {
    const { container } = render(<LanguageBadge language={language} />);
    expect(screen.getByText(languageCode(language))).toBeInTheDocument();
    const flag = container.querySelector("img");
    expect(flag).toHaveAttribute("alt", "");
    expect(flag?.getAttribute("src")).toMatch(/\/flags\/(us|br|es|cn)\.svg$/);
  });

  it("maps each language to its own flag", () => {
    const sources = SUPPORTED_LANGUAGES.map((language) => {
      const { container, unmount } = render(<LanguageBadge language={language} />);
      const src = container.querySelector("img")?.getAttribute("src") ?? "";
      unmount();
      return src.split("/").pop();
    });
    expect(sources).toEqual(["us.svg", "br.svg", "es.svg", "cn.svg"]);
  });
});

describe("LanguageSelector", () => {
  it("shows the badge of the current language and names it for screen readers", () => {
    render(<LanguageSelector value="pt-BR" onSelect={vi.fn()} />);
    const trigger = screen.getByRole("combobox", { name: /Português \(Brasil\)/ });
    expect(trigger).toHaveTextContent("PT-BR");
  });

  it("lists the four languages by their own names and selects another one", async () => {
    const onSelect = vi.fn();
    render(<LanguageSelector value="en-US" onSelect={onSelect} />);
    await userEvent.click(screen.getByRole("combobox"));
    const options = await screen.findAllByRole("option");
    expect(options.map((option) => option.textContent)).toEqual(
      SUPPORTED_LANGUAGES.map((language) => `${languageCode(language)}${nativeName(language)}`),
    );
    expect(screen.getByRole("option", { name: "中文 (简体)" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("option", { name: "Español" }));
    expect(onSelect).toHaveBeenCalledWith("es-ES");
  });

  it("can be chosen with the keyboard", async () => {
    const onSelect = vi.fn();
    render(<LanguageSelector value="en-US" onSelect={onSelect} />);
    screen.getByRole("combobox").focus();
    await userEvent.keyboard("{Enter}");
    await screen.findAllByRole("option");
    await userEvent.keyboard("{ArrowDown}{Enter}");
    expect(onSelect).toHaveBeenCalledWith("pt-BR");
  });

  it("does nothing when the current language is picked again", async () => {
    const onSelect = vi.fn();
    render(<LanguageSelector value="en-US" onSelect={onSelect} />);
    await userEvent.click(screen.getByRole("combobox"));
    await userEvent.click(await screen.findByRole("option", { name: "English" }));
    expect(onSelect).not.toHaveBeenCalled();
  });
});
