"use client";
import { Moon, Sun } from "lucide-react";
import { useSyncExternalStore } from "react";
import { useTranslation } from "react-i18next";
import { useEffectiveTheme } from "@/theme/ThemeProvider";
import { cn } from "@/lib/cva.config";

const subscribeNever = () => () => undefined;

export default function ThemeSwitch({ className }: { className?: string }) {
  const { t } = useTranslation();
  const { theme, select } = useEffectiveTheme();
  const mounted = useSyncExternalStore(subscribeNever, () => true, () => false);
  const dark = mounted && theme === "dark";
  return (
    <button
      type="button"
      role="switch"
      aria-checked={dark}
      aria-label={t("themeToggle.darkMode")}
      title={t("themeToggle.darkMode")}
      data-slot="theme-switch"
      onClick={() => select(dark ? "light" : "dark")}
      className={cn(
        "relative flex h-7 w-13 shrink-0 cursor-pointer items-center rounded-full border border-border bg-muted outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50",
        className,
      )}
    >
      <Sun aria-hidden className="absolute left-1.5 size-4 text-muted-foreground" />
      <Moon aria-hidden className="absolute right-1.5 size-4 text-muted-foreground" />
      <span
        aria-hidden
        className={cn(
          "absolute top-0.5 flex size-5 items-center justify-center rounded-full bg-primary text-primary-foreground shadow transition-all",
          dark ? "left-6.5" : "left-0.5",
        )}
      >
        {dark ? <Moon className="size-3" /> : <Sun className="size-3" />}
      </span>
    </button>
  );
}
