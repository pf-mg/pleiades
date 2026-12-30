"use client";
import { CircleHelp, Copy, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { PleiadesApiError, usePleiadesChange } from "@/lib/pleiades/api";
import {
  CHART_RANGES,
  QUOTA_WINDOWS,
  barHeights,
  exceededWindows,
  formatDay,
  parseLimit,
  sharePercent,
  usagePercent,
  userDetailHref,
  userQuotaPath,
} from "@/lib/pleiades/logic";
import type { ChartRange, DuplicateRef, ModelUsage, QuotaUser, UsageDay, WindowLimits, WindowName, WindowUse } from "@/lib/pleiades/types";
import { modelLabel } from "@/lib/pleiades/modelLabel";
import { FIELD_CLASS, Field, useNumberFormat } from "./PleiadesShared";

export function GatewayErrorNote({ error }: { error: Error | null }) {
  const { t, i18n } = useTranslation();
  if (!error) return null;
  const apiError = error instanceof PleiadesApiError ? error : null;
  const key = `pleiades.errors.${apiError?.code}`;
  const text = (() => {
    if (apiError?.status === 403) return t("pleiades.common.forbidden");
    if (apiError && i18n.exists(key)) return t(key as never);
    return error.message || t("pleiades.common.error");
  })();
  return (
    <Alert role="alert" className="border-destructive">
      <AlertDescription>{text}</AlertDescription>
    </Alert>
  );
}

export function RangePicker({ value, onChange }: { value: ChartRange; onChange: (range: ChartRange) => void }) {
  const { t } = useTranslation();
  return (
    <div role="group" aria-label={t("pleiades.quotas.range")} className="flex gap-2">
      {CHART_RANGES.map((days) => (
        <Button key={days} size="sm" variant={days === value ? "default" : "outline"} aria-pressed={days === value} onClick={() => onChange(days)}>
          {t("pleiades.quotas.rangeDays", { days })}
        </Button>
      ))}
    </div>
  );
}

export function StatCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border bg-card p-4 text-card-foreground">
      <div className="text-xs font-medium text-muted-foreground">{label}</div>
      <div className="mt-1 text-2xl font-semibold">{value}</div>
    </div>
  );
}

export function UsageChart({ series, days }: { series: UsageDay[]; days: number }) {
  const { t, i18n } = useTranslation();
  const number = useNumberFormat(0);
  const heights = barHeights(series);
  if (series.length === 0 || series.every((day) => day.weighted_tokens <= 0)) {
    return <p className="text-sm text-muted-foreground">{t("pleiades.quotas.chartEmpty")}</p>;
  }
  return (
    <div className="flex flex-col gap-3">
      <div role="img" aria-label={t("pleiades.quotas.chartLabel", { days })} className="flex h-40 items-end gap-0.5 border-b border-border">
        {series.map((day, index) => (
          <div
            key={day.day}
            title={`${formatDay(day.day, i18n.language)}: ${number(day.weighted_tokens)}`}
            className="flex-1 rounded-t-sm bg-chart-1"
            style={{ height: `${heights[index]}%` }}
          />
        ))}
      </div>
      <details>
        <summary className="cursor-pointer text-sm text-muted-foreground">{t("pleiades.quotas.chartTable")}</summary>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{t("pleiades.quotas.colDay")}</TableHead>
              <TableHead>{t("pleiades.quotas.summaryWeighted")}</TableHead>
              <TableHead>{t("pleiades.quotas.requests")}</TableHead>
              <TableHead>{t("pleiades.quotas.inputTokens")}</TableHead>
              <TableHead>{t("pleiades.quotas.outputTokens")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {series.map((day) => (
              <TableRow key={day.day}>
                <TableCell>{formatDay(day.day, i18n.language)}</TableCell>
                <TableCell>{number(day.weighted_tokens)}</TableCell>
                <TableCell>{number(day.requests)}</TableCell>
                <TableCell>{number(day.input_tokens)}</TableCell>
                <TableCell>{number(day.output_tokens)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </details>
    </div>
  );
}

export function ModelBreakdown({ models }: { models: ModelUsage[] }) {
  const { t } = useTranslation();
  const number = useNumberFormat(0);
  if (models.length === 0) return <p className="text-sm text-muted-foreground">{t("pleiades.quotas.chartEmpty")}</p>;
  const total = models.reduce((sum, row) => sum + row.weighted_tokens, 0);
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>{t("pleiades.common.model")}</TableHead>
          <TableHead>{t("pleiades.quotas.requests")}</TableHead>
          <TableHead>{t("pleiades.quotas.inputTokens")}</TableHead>
          <TableHead>{t("pleiades.quotas.outputTokens")}</TableHead>
          <TableHead>{t("pleiades.quotas.summaryWeighted")}</TableHead>
          <TableHead>{t("pleiades.quotas.share")}</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {models.map((row) => (
          <TableRow key={row.model}>
            <TableCell>{modelLabel(row.model)}</TableCell>
            <TableCell>{number(row.requests)}</TableCell>
            <TableCell>{number(row.input_tokens)}</TableCell>
            <TableCell>{number(row.output_tokens)}</TableCell>
            <TableCell>{number(row.weighted_tokens)}</TableCell>
            <TableCell>{sharePercent(row.weighted_tokens, total)}%</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

export function WindowUsage({ use, label }: { use: WindowUse; label: string }) {
  const { t } = useTranslation();
  const number = useNumberFormat(0);
  const percent = usagePercent(use);
  return (
    <div>
      <div className="text-sm">
        {number(use.used)} / {use.limit === null ? t("pleiades.quotas.noLimit") : number(use.limit)}
      </div>
      {percent !== null && (
        <div role="progressbar" aria-label={label} aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100} className="mt-1 h-1.5 w-28 rounded bg-muted">
          <div className={`h-full rounded ${use.exceeded ? "bg-destructive" : "bg-primary"}`} style={{ width: `${percent}%` }} />
        </div>
      )}
    </div>
  );
}

export function OverMarker({ user }: { user: Pick<QuotaUser, "windows"> }) {
  const { t } = useTranslation();
  const windows = exceededWindows(user);
  if (windows.length === 0) return null;
  return (
    <Badge variant="outline">
      <TriangleAlert aria-hidden="true" className="text-destructive" />
      {t("pleiades.quotas.overLimit", { windows: windows.map((w) => t(`pleiades.windows.${w}`)).join(", ") })}
    </Badge>
  );
}

export function UnknownUserBadge() {
  const { t } = useTranslation();
  return (
    <Badge variant="outline">
      <CircleHelp aria-hidden="true" />
      {t("pleiades.quotas.unknownUser")}
    </Badge>
  );
}

export function DuplicateMarker({ duplicates, detailed = false }: { duplicates: DuplicateRef[]; detailed?: boolean }) {
  const { t } = useTranslation();
  if (duplicates.length === 0) return null;
  return (
    <div className="flex flex-col gap-1">
      <Badge variant="outline">
        <Copy aria-hidden="true" />
        {t("pleiades.quotas.duplicate")}
      </Badge>
      {detailed && (
        <ul className="text-sm text-muted-foreground">
          {duplicates.map((other) => (
            <li key={other.user_id}>
              <Link href={userDetailHref(other.user_id)} className="underline">
                {other.email}
              </Link>{" "}
              <code className="text-xs">{other.user_id}</code>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const initialValues = (override: WindowLimits | null): Record<WindowName, string> => ({
  "5h": override?.["5h"]?.toString() ?? "",
  week: override?.week?.toString() ?? "",
  month: override?.month?.toString() ?? "",
});

export function OverrideForm({ userId, defaults, override }: { userId: string; defaults: WindowLimits; override: WindowLimits | null }) {
  const { t } = useTranslation();
  const change = usePleiadesChange();
  const [values, setValues] = useState(() => initialValues(override));
  const [invalid, setInvalid] = useState(false);
  const submit = () => {
    const parsed = QUOTA_WINDOWS.map((w) => [w, parseLimit(values[w])] as const);
    if (parsed.some(([, v]) => v === "invalid")) {
      setInvalid(true);
      return;
    }
    setInvalid(false);
    change.mutate({ method: "PUT", path: userQuotaPath(userId), body: { limits: Object.fromEntries(parsed) } });
  };
  return (
    <form
      aria-label={t("pleiades.quotas.overrideForm")}
      className="flex flex-wrap items-end gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      {QUOTA_WINDOWS.map((w) => (
        <Field key={w} label={t("pleiades.quotas.limitOf", { window: t(`pleiades.windows.${w}`) })} htmlFor={`quota-${w}`}>
          <input
            id={`quota-${w}`}
            inputMode="numeric"
            placeholder={defaults[w] === null ? t("pleiades.quotas.noLimit") : String(defaults[w])}
            className={FIELD_CLASS}
            value={values[w]}
            onChange={(event) => setValues((current) => ({ ...current, [w]: event.target.value }))}
          />
        </Field>
      ))}
      <Button type="submit" disabled={change.isPending}>
        {t("pleiades.common.save")}
      </Button>
      <Button
        type="button"
        variant="outline"
        disabled={override === null || change.isPending}
        onClick={() => change.mutate({ method: "DELETE", path: userQuotaPath(userId) })}
      >
        {t("pleiades.quotas.removeOverride")}
      </Button>
      {invalid && (
        <p role="alert" className="w-full text-sm font-medium text-foreground">
          {t("pleiades.quotas.invalid")}
        </p>
      )}
      {change.isSuccess && <p className="w-full text-sm text-muted-foreground">{t("pleiades.common.saved")}</p>}
      <div className="w-full">
        <GatewayErrorNote error={change.error} />
      </div>
    </form>
  );
}
