import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import ThemeProvider from "@/theme/ThemeProvider";
import ThemeSwitch from "./ThemeSwitch";

const setSystemTheme = (system: "light" | "dark") => {
  window.matchMedia = ((query: string) => ({
    matches: query.includes("dark") && system === "dark",
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    addListener: () => undefined,
    removeListener: () => undefined,
    dispatchEvent: () => false,
    onchange: null,
  })) as typeof window.matchMedia;
};

const renderSwitch = () =>
  render(
    <ThemeProvider>
      <ThemeSwitch />
    </ThemeProvider>,
  );

const darkSwitch = () => screen.getByRole("switch", { name: "Dark mode" });

beforeEach(() => {
  localStorage.clear();
  document.documentElement.classList.remove("dark", "light");
});

afterEach(() => {
  document.documentElement.classList.remove("dark", "light");
});

describe("ThemeSwitch", () => {
  it("shows the system theme when nothing is stored", async () => {
    setSystemTheme("dark");
    renderSwitch();
    expect(await screen.findByRole("switch", { name: "Dark mode", checked: true })).toBeInTheDocument();
    expect(localStorage.getItem("theme")).toBeNull();
  });

  it("stores the opposite theme when it differs from the system and deletes it when it matches again", async () => {
    setSystemTheme("light");
    renderSwitch();
    await userEvent.click(darkSwitch());
    expect(darkSwitch()).toBeChecked();
    expect(localStorage.getItem("theme")).toBe("dark");
    expect(document.documentElement).toHaveClass("dark");
    await userEvent.click(darkSwitch());
    expect(darkSwitch()).not.toBeChecked();
    expect(localStorage.getItem("theme")).toBeNull();
    expect(document.documentElement).toHaveClass("light");
  });

  it("keeps a stored override whatever the system says", async () => {
    setSystemTheme("dark");
    localStorage.setItem("theme", "light");
    renderSwitch();
    expect(await screen.findByRole("switch", { name: "Dark mode", checked: false })).toBeInTheDocument();
  });

  it("is operable with the keyboard", async () => {
    setSystemTheme("light");
    renderSwitch();
    darkSwitch().focus();
    await userEvent.keyboard("{Enter}");
    expect(darkSwitch()).toBeChecked();
    await userEvent.keyboard(" ");
    expect(darkSwitch()).not.toBeChecked();
  });

  it("drops a stored value that is not light or dark", () => {
    setSystemTheme("light");
    localStorage.setItem("theme", "system");
    renderSwitch();
    expect(localStorage.getItem("theme")).toBeNull();
  });
});
