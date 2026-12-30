"use client";
import { ThemeProvider as NextThemesProvider, useTheme } from "next-themes";
import { useCallback, useEffect } from "react";
import { sanitizeTheme, themeToStore, type Theme } from "@/i18n/resolve";
import { THEME_STORAGE_KEY } from "./themeScript";

const THEME_NAMES = ["light", "dark"];

const removeStoredTheme = () => {
  try {
    window.localStorage.removeItem(THEME_STORAGE_KEY);
  } catch {
    return;
  }
};

function StoredThemeCleaner() {
  useEffect(() => {
    try {
      const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
      if (stored !== null && sanitizeTheme(stored) === null) removeStoredTheme();
    } catch {
      return;
    }
  }, []);
  return null;
}

export default function ThemeProvider({ children }: { children: React.ReactNode }) {
  return (
    <NextThemesProvider
      attribute="class"
      defaultTheme="system"
      enableSystem
      storageKey={THEME_STORAGE_KEY}
      themes={THEME_NAMES}
      disableTransitionOnChange
    >
      <StoredThemeCleaner />
      {children}
    </NextThemesProvider>
  );
}

export type EffectiveThemeControls = {
  readonly theme: Theme | undefined;
  readonly select: (next: Theme) => void;
};

export function useEffectiveTheme(): EffectiveThemeControls {
  const { resolvedTheme, systemTheme, setTheme } = useTheme();
  const select = useCallback(
    (next: Theme) => {
      const system: Theme = systemTheme === "dark" ? "dark" : "light";
      const toStore = themeToStore(next, system);
      setTheme(toStore ?? "system");
      if (toStore === null) removeStoredTheme();
    },
    [setTheme, systemTheme],
  );
  return { theme: sanitizeTheme(resolvedTheme) ?? undefined, select };
}
