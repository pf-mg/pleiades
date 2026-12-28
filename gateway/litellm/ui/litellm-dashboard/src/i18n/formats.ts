import type { Formatter } from "i18next";

import { FALLBACK_LANGUAGE } from "./defaultLanguage";

type DateInput = Date | number | string;
type InterpolationOptions = { readonly interpolationkey?: string };
type Build<Value, Options> = (lng: string, options: Options) => (value: Value) => string;

const cacheKey = (language: string, options: InterpolationOptions): string | null => {
  try {
    return (
      language + JSON.stringify(options, (name, option) => (name === options.interpolationkey ? undefined : option))
    );
  } catch {
    return null;
  }
};

export const cachedFormat = <Value, Options extends object>(build: Build<Value, Options>) => {
  const renders = new Map<string, (value: Value) => string>();
  return (value: Value, lng: string | undefined, options: Options & InterpolationOptions): string => {
    const language = (lng ?? FALLBACK_LANGUAGE).replaceAll("_", "-");
    const key = cacheKey(language, options);
    if (key === null) return build(language, options)(value);
    const existing = renders.get(key);
    if (existing) return existing(value);
    const render = build(language, options);
    renders.set(key, render);
    return render(value);
  };
};

const dateFormat = (preset: Intl.DateTimeFormatOptions) =>
  cachedFormat((lng, options: Intl.DateTimeFormatOptions) => {
    const format = localeDateTimeFormat(lng, { ...options, ...preset });
    return (value: DateInput) => format.format(new Date(value));
  });

const USD = { style: "currency", currency: "USD", currencyDisplay: "symbol" } as const;
const COMPACT = { notation: "compact", maximumFractionDigits: 1 } as const;
const MONTH_DAY = { month: "short", day: "numeric" } as const;
const DATE = { ...MONTH_DAY, year: "numeric" } as const;
const CLOCK = { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" } as const;
const localeDateTimeFormat = (language: string, options: Intl.DateTimeFormatOptions) => {
  const locale = language.replaceAll("_", "-");
  const chineseClock = /^zh(?:-|$)/i.test(locale) && (options.hour || options.timeStyle);
  if (!chineseClock) return new Intl.DateTimeFormat(locale, options);
  const chineseOptions: Intl.DateTimeFormatOptions = {
    ...options,
    hour12: undefined,
    hourCycle: "h23",
    ...(options.hour && { hour: "2-digit" }),
  };
  return new Intl.DateTimeFormat(locale, chineseOptions);
};

export const formatLocalizedDate = cachedFormat((language, options: Intl.DateTimeFormatOptions) => {
  const formatter = localeDateTimeFormat(language, options);
  return (date: Date) => formatter.format(date);
});

export const formatDateWithEnglishPattern = (
  date: Date,
  language: string,
  english: string,
  options: Intl.DateTimeFormatOptions,
): string =>
  !language || language.startsWith("en") || Number.isNaN(date.getTime())
    ? english
    : formatLocalizedDate(date, language, options);

const LOCAL_DATE = { year: "numeric", month: "short", day: "numeric" } as const;
const LOCAL_TIME = { hour: "numeric", minute: "2-digit", hour12: true } as const;

export const localTimestampParts = (value: string | Date, language: string) => {
  const date = new Date(value);
  return {
    date: date.toLocaleDateString(language, LOCAL_DATE),
    time: Number.isNaN(date.getTime())
      ? date.toLocaleTimeString(language, LOCAL_TIME)
      : formatLocalizedDate(date, language, LOCAL_TIME),
  };
};
const NUMERIC_DATE_TIME = {
  year: "numeric",
  month: "numeric",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
  second: "2-digit",
} as const;

type UnitDisplay = "short" | "long" | "narrow";
export interface DurationOptions {
  unitDisplay?: UnitDisplay;
}
const unitFormat = (language: string, unit: string, unitDisplay: UnitDisplay, digits = 0) =>
  new Intl.NumberFormat(language, { style: "unit", unit, unitDisplay, maximumFractionDigits: digits });
const durationFormat = (language: string, { unitDisplay = "short" }: DurationOptions) => {
  const hours = unitFormat(language, "hour", unitDisplay);
  const minutes = unitFormat(language, "minute", unitDisplay);
  const list = new Intl.ListFormat(language, { type: "unit", style: unitDisplay });
  return (totalSeconds: number): string => {
    if (!Number.isFinite(totalSeconds)) return "";
    const wholeMinutes = Math.ceil(Math.max(0, totalSeconds) / 60);
    const hourPart = Math.floor(wholeMinutes / 60);
    const minutePart = wholeMinutes % 60;
    const parts = [
      ...(hourPart > 0 ? [hours.format(hourPart)] : []),
      ...(minutePart > 0 || hourPart === 0 ? [minutes.format(minutePart)] : []),
    ];
    return list.format(parts);
  };
};
const RELATIVE_STEPS: readonly (readonly [Intl.RelativeTimeFormatUnit, number])[] = [
  ["second", 1],
  ["minute", 60],
  ["hour", 3600],
  ["day", 86400],
];
export const relativeTimeParts = (deltaSeconds: number): { value: number; range: Intl.RelativeTimeFormatUnit } => {
  const magnitude = Math.abs(deltaSeconds);
  const [range, size] = [...RELATIVE_STEPS].reverse().find(([, step]) => magnitude >= step) ?? RELATIVE_STEPS[0];
  return { value: Math.trunc(deltaSeconds / size), range };
};
const FORMATS = {
  number: cachedFormat((lng, options: Intl.NumberFormatOptions) => {
    const format = new Intl.NumberFormat(lng, { ...options, currency: USD.currency });
    return (value: number) => format.format(value);
  }),
  compact: cachedFormat((lng, options: Intl.NumberFormatOptions) => {
    const format = new Intl.NumberFormat(lng, { ...options, ...COMPACT, currency: USD.currency });
    return (value: number) => format.format(value);
  }),
  usd: cachedFormat((lng, options: Intl.NumberFormatOptions) => {
    const format = new Intl.NumberFormat(lng, { ...options, ...USD });
    return (value: number) => format.format(value);
  }),
  relativetime: cachedFormat(
    (lng, options: Intl.RelativeTimeFormatOptions & { range?: Intl.RelativeTimeFormatUnit }) => {
      const format = new Intl.RelativeTimeFormat(lng, options);
      return (value: number) => format.format(value, options.range ?? "day");
    },
  ),
  duration: cachedFormat(durationFormat),
  seconds: cachedFormat((lng, options: Intl.NumberFormatOptions & { unitDisplay?: UnitDisplay }) => {
    const format = unitFormat(lng, "second", options.unitDisplay ?? "short", options.maximumFractionDigits ?? 1);
    return (value: number) => format.format(value);
  }),
  gigabytes: cachedFormat((lng, options: Intl.NumberFormatOptions) => {
    const format = unitFormat(lng, "gigabyte", "short", options.maximumFractionDigits ?? 1);
    return (value: number) => format.format(value);
  }),
  percent: cachedFormat((lng, options: Intl.NumberFormatOptions) => {
    const format = new Intl.NumberFormat(lng, { maximumFractionDigits: 1, ...options, style: "percent" });
    return (value: number) => format.format(value);
  }),
  date: dateFormat(DATE),
  monthday: dateFormat(MONTH_DAY),
  monthdaytime: dateFormat({ ...MONTH_DAY, ...CLOCK }),
  timestamp: dateFormat({ ...DATE, ...CLOCK }),
  numericdatetime: dateFormat(NUMERIC_DATE_TIME),
};

export const formatDuration = (totalSeconds: number, language: string, options: DurationOptions = {}): string =>
  FORMATS.duration(totalSeconds, language, options);
export const formatSeconds = (value: number, language: string, options: Intl.NumberFormatOptions = {}): string =>
  FORMATS.seconds(value, language, options);
export const formatGigabytes = (value: number, language: string, options: Intl.NumberFormatOptions = {}): string =>
  FORMATS.gigabytes(value, language, options);
export const formatPercent = (fraction: number, language: string, options: Intl.NumberFormatOptions = {}): string =>
  FORMATS.percent(fraction, language, options);
export const formatRelativeTime = (timestamp: string | number | Date, now: number, language: string): string => {
  const { value, range } = relativeTimeParts((new Date(timestamp).getTime() - now) / 1000);
  return FORMATS.relativetime(value, language, { numeric: "auto", range });
};
export const registerFormats = (formatter: Formatter): void =>
  Object.entries(FORMATS).forEach(([name, format]) => formatter.add(name, format));
