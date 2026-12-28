"use client";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import {
  formatDuration,
  formatGigabytes,
  formatLocalizedDate,
  formatPercent,
  formatRelativeTime,
  formatSeconds,
  type DurationOptions,
} from "@/i18n/formats";
import type { OverviewRange } from "@/lib/pleiades/types";

const TICK_OPTIONS: Record<OverviewRange, Intl.DateTimeFormatOptions> = {
  "24h": { hour: "2-digit", minute: "2-digit", hourCycle: "h23" },
  "7d": { month: "short", day: "numeric", hour: "2-digit", hourCycle: "h23" },
  "30d": { month: "short", day: "numeric" },
};

const EXACT_OPTIONS: Intl.DateTimeFormatOptions = { dateStyle: "short", timeStyle: "medium" };

export function usePanelFormats() {
  const { i18n } = useTranslation();
  const language = i18n.language;
  return useMemo(
    () => ({
      language,
      number: (value: number | null | undefined, digits = 1): string =>
        value === null || value === undefined ? "-" : new Intl.NumberFormat(language, { maximumFractionDigits: digits }).format(value),
      compact: (value: number): string => new Intl.NumberFormat(language, { notation: "compact", maximumFractionDigits: 1 }).format(value),
      gigabytes: (value: number): string => formatGigabytes(value, language),
      percent: (fraction: number, digits = 1): string => formatPercent(fraction, language, { minimumFractionDigits: digits, maximumFractionDigits: digits }),
      seconds: (value: number): string => formatSeconds(value, language),
      duration: (seconds: number, options?: DurationOptions): string => formatDuration(seconds, language, options),
      relative: (timestamp: string | null | undefined, now: number): string =>
        timestamp ? formatRelativeTime(timestamp, now, language) : "-",
      exact: (timestamp: string | null | undefined): string =>
        timestamp ? formatLocalizedDate(new Date(timestamp), language, EXACT_OPTIONS) : "-",
      tick: (range: OverviewRange, timestamp: string): string => formatLocalizedDate(new Date(timestamp), language, TICK_OPTIONS[range]),
    }),
    [language],
  );
}
