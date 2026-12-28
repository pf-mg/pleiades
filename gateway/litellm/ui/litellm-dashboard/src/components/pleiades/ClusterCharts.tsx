"use client";
import type { UseQueryResult } from "@tanstack/react-query";
import type { ParseKeys } from "i18next";
import { useTranslation } from "react-i18next";
import { Bar, BarChart, CartesianGrid, ComposedChart, Line, LineChart, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "@/components/ui/button";
import { ChartContainer, type ChartConfig } from "@/components/ui/chart";
import { Skeleton } from "@/components/ui/skeleton";
import { modelBars, vramBars } from "@/lib/pleiades/logic";
import type { Available, JobTimePoint, Overview, OverviewRange, RequestsPoint, VramWorkerEntry } from "@/lib/pleiades/types";
import { usePanelFormats } from "./usePanelFormats";

type Swatch = "bar" | "solid" | "dashed" | "dotted";

interface LegendEntry {
  key: string;
  label: string;
  swatch: Swatch;
  token: Token;
}

type Token = "chart-1" | "chart-2" | "chart-3" | "chart-4" | "chart-5";

const TOKEN_STYLE: Record<Token, { fillClass: string; strokeClass: string; bgClass: string }> = {
  "chart-1": { fillClass: "fill-chart-1", strokeClass: "stroke-chart-1", bgClass: "bg-chart-1" },
  "chart-2": { fillClass: "fill-chart-2", strokeClass: "stroke-chart-2", bgClass: "bg-chart-2" },
  "chart-3": { fillClass: "fill-chart-3", strokeClass: "stroke-chart-3", bgClass: "bg-chart-3" },
  "chart-4": { fillClass: "fill-chart-4", strokeClass: "stroke-chart-4", bgClass: "bg-chart-4" },
  "chart-5": { fillClass: "fill-chart-5", strokeClass: "stroke-chart-5", bgClass: "bg-chart-5" },
};

const DASH: Record<Swatch, string | undefined> = { bar: undefined, solid: undefined, dashed: "6 3", dotted: "2 4" };

function LegendSwatch({ swatch, token }: { swatch: Swatch; token: Token }) {
  return (
    <svg aria-hidden="true" width="20" height="10" className="shrink-0">
      {swatch === "bar" ? (
        <rect width="20" height="10" rx="2" className={TOKEN_STYLE[token].fillClass} />
      ) : (
        <line x1="0" y1="5" x2="20" y2="5" strokeWidth="2" strokeDasharray={DASH[swatch]} className={TOKEN_STYLE[token].strokeClass} />
      )}
    </svg>
  );
}

function Legend({ entries }: { entries: LegendEntry[] }) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs" data-testid="chart-legend">
      {entries.map((entry) => (
        <li key={entry.key} className="inline-flex items-center gap-2">
          <LegendSwatch swatch={entry.swatch} token={entry.token} />
          {entry.label}
        </li>
      ))}
    </ul>
  );
}

interface TipRow {
  name: string;
  value: string;
  token: Token;
}

function Tip({ active, title, rows }: { active?: boolean; title: string; rows: TipRow[] }) {
  if (!active || rows.length === 0) return null;
  return (
    <div className="rounded-md border bg-popover px-3 py-2 text-xs text-popover-foreground shadow-md">
      {title && <div className="mb-1 font-medium">{title}</div>}
      <ul className="flex flex-col gap-0.5">
        {rows.map((row) => (
          <li key={row.name} className="flex items-center justify-between gap-4">
            <span className="inline-flex items-center gap-2">
              <span aria-hidden="true" className={`size-2 rounded-full ${TOKEN_STYLE[row.token].bgClass}`} />
              {row.name}
            </span>
            <span className="font-medium">{row.value}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

type Formats = ReturnType<typeof usePanelFormats>;

interface TipProps {
  active?: boolean;
  payload?: ReadonlyArray<{ payload?: unknown }>;
  formats: Formats;
  legend: LegendEntry[];
}

function RequestsTip({ active, payload, formats, legend }: TipProps) {
  const point = payload?.[0]?.payload as RequestsPoint | undefined;
  if (!point) return null;
  const values = [point.local, point.upstream, point.real_tokens, point.weighted_tokens];
  const rows = legend.map((entry, index) => ({ name: entry.label, value: formats.number(values[index], 0), token: entry.token }));
  return <Tip active={active} title={formats.exact(point.t)} rows={rows} />;
}

function secondsText(value: number | null, formats: Formats): string {
  return value === null ? "-" : formats.seconds(value);
}

function JobTimeTip({ active, payload, formats, legend }: TipProps) {
  const point = payload?.[0]?.payload as JobTimePoint | undefined;
  if (!point) return null;
  const values = [point.p50_seconds, point.p95_seconds, point.queue_p95_seconds];
  const rows = legend.map((entry, index) => ({ name: entry.label, value: secondsText(values[index], formats), token: entry.token }));
  return <Tip active={active} title={formats.exact(point.t)} rows={rows} />;
}

function VramTip({ active, payload, formats, legend, usableLabel }: TipProps & { usableLabel: string }) {
  const row = payload?.[0]?.payload as VramWorkerEntry | undefined;
  if (!row) return null;
  const rows = [
    { name: legend[0].label, value: formats.gigabytes(row.used_gb), token: legend[0].token },
    { name: usableLabel, value: formats.gigabytes(row.usable_gb), token: legend[1].token },
  ];
  return <Tip active={active} title={row.name} rows={rows} />;
}

function ModelTip({ active, payload, formats, legend }: TipProps) {
  const row = payload?.[0]?.payload as { model: string; count: number } | undefined;
  if (!row) return null;
  return <Tip active={active} title={row.model} rows={[{ name: legend[0].label, value: formats.number(row.count, 0), token: legend[0].token }]} />;
}
type ChartStatus = "loading" | "error" | "empty" | "ready";

interface ChartCardProps {
  id: string;
  title: string;
  subtitle: string;
  status: ChartStatus;
  emptyText: string;
  onRetry: () => void;
  legend: LegendEntry[];
  alt: string;
  children: React.ReactNode;
}

function ChartCard({ id, title, subtitle, status, emptyText, onRetry, legend, alt, children }: ChartCardProps) {
  const { t } = useTranslation();
  return (
    <section aria-labelledby={`chart-${id}`} data-testid={`chart-${id}`} className="flex min-h-72 flex-col gap-2 rounded-lg border bg-card p-4 text-card-foreground">
      <div>
        <h3 id={`chart-${id}`} className="text-sm font-semibold">
          {title}
        </h3>
        <p className="text-xs text-muted-foreground">{subtitle}</p>
      </div>
      {status === "loading" && <Skeleton className="h-[220px] w-full" data-testid={`chart-${id}-loading`} />}
      {status === "error" && (
        <div className="flex h-[220px] flex-col items-start justify-center gap-2" role="alert">
          <p className="text-sm">{t("pleiades.cluster.charts.error")}</p>
          <Button variant="outline" size="sm" aria-label={t("pleiades.cluster.charts.retryLabel", { chart: title })} onClick={onRetry}>
            {t("pleiades.common.retry")}
          </Button>
        </div>
      )}
      {status === "empty" && <p className="flex h-[220px] items-center text-sm text-muted-foreground">{emptyText}</p>}
      {status === "ready" && (
        <>
          <div role="img" aria-label={alt}>
            {children}
          </div>
          <Legend entries={legend} />
        </>
      )}
    </section>
  );
}

function statusOf<T>(query: UseQueryResult<Overview, Error>, pick: (overview: Overview) => Available<T>, isEmpty: (data: T) => boolean): ChartStatus {
  if (query.isPending) return "loading";
  if (query.isError) return "error";
  const section = pick(query.data);
  if (!section.available) return "error";
  return isEmpty(section) ? "empty" : "ready";
}

const CHART_CLASS = "aspect-auto h-[220px] w-full justify-start";
const AXIS = { tickLine: false, axisLine: false } as const;

function useChartText(range: OverviewRange) {
  const { t } = useTranslation();
  return {
    range: t(`pleiades.cluster.charts.rangeText.${range}` as ParseKeys),
    bucket: t(`pleiades.cluster.charts.bucket.${range}` as ParseKeys),
  };
}

interface ChartProps {
  query: UseQueryResult<Overview, Error>;
  range: OverviewRange;
}

export function RequestsChart({ query, range }: ChartProps) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const text = useChartText(range);
  const status = statusOf(query, (o) => o.charts.requests_tokens, (d) => d.totals.requests === 0 && d.totals.real_tokens === 0);
  const section = query.data?.charts.requests_tokens;
  const data = section?.available ? section : null;
  const legend: LegendEntry[] = [
    { key: "local", label: t("pleiades.cluster.charts.requests.local"), swatch: "bar", token: "chart-1" },
    { key: "upstream", label: t("pleiades.cluster.charts.requests.upstream"), swatch: "bar", token: "chart-2" },
    { key: "real", label: t("pleiades.cluster.charts.requests.realTokens"), swatch: "solid", token: "chart-3" },
    { key: "weighted", label: t("pleiades.cluster.charts.requests.weightedTokens"), swatch: "dashed", token: "chart-4" },
  ];
  const config: ChartConfig = {
    local: { label: legend[0].label, color: "var(--chart-1)" },
    upstream: { label: legend[1].label, color: "var(--chart-2)" },
    real_tokens: { label: legend[2].label, color: "var(--chart-3)" },
    weighted_tokens: { label: legend[3].label, color: "var(--chart-4)" },
  };
  const totals = data?.totals;
  return (
    <ChartCard
      id="requests"
      title={t("pleiades.cluster.charts.requests.title")}
      subtitle={t("pleiades.cluster.charts.requests.subtitle", text)}
      status={status}
      emptyText={t("pleiades.cluster.charts.empty")}
      onRetry={() => void query.refetch()}
      legend={legend}
      alt={
        totals
          ? t("pleiades.cluster.charts.requests.alt", {
              requests: formats.number(totals.requests, 0),
              local: formats.number(totals.local, 0),
              upstream: formats.number(totals.upstream, 0),
              real: formats.number(totals.real_tokens, 0),
              weighted: formats.number(totals.weighted_tokens, 0),
            })
          : ""
      }
    >
      <ChartContainer config={config} className={CHART_CLASS}>
        <ComposedChart data={data?.points ?? []}>
          <CartesianGrid vertical={false} stroke="var(--border)" />
          <XAxis dataKey="t" {...AXIS} minTickGap={24} tickFormatter={(value: string) => formats.tick(range, value)} />
          <YAxis yAxisId="requests" {...AXIS} width={44} allowDecimals={false} tickFormatter={(v: number) => formats.compact(v)} label={{ value: t("pleiades.cluster.charts.requests.axisRequests"), angle: -90, position: "insideLeft" }} />
          <YAxis yAxisId="tokens" orientation="right" {...AXIS} width={52} tickFormatter={(v: number) => formats.compact(v)} label={{ value: t("pleiades.cluster.charts.requests.axisTokens"), angle: 90, position: "insideRight" }} />
          <Tooltip content={({ active, payload }) => <RequestsTip active={active} payload={payload} formats={formats} legend={legend} />} />
          <Bar yAxisId="requests" dataKey="local" stackId="requests" fill="var(--color-local)" isAnimationActive={false} />
          <Bar yAxisId="requests" dataKey="upstream" stackId="requests" fill="var(--color-upstream)" stroke="var(--color-upstream)" strokeDasharray="3 2" fillOpacity={0.7} isAnimationActive={false} />
          <Line yAxisId="tokens" dataKey="real_tokens" type="monotone" stroke="var(--color-real_tokens)" strokeWidth={2} dot={false} isAnimationActive={false} />
          <Line yAxisId="tokens" dataKey="weighted_tokens" type="monotone" stroke="var(--color-weighted_tokens)" strokeWidth={2} strokeDasharray="6 3" dot={false} isAnimationActive={false} />
        </ComposedChart>
      </ChartContainer>
    </ChartCard>
  );
}

export function JobTimeChart({ query, range }: ChartProps) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const text = useChartText(range);
  const status = statusOf(query, (o) => o.charts.job_time, (d) => d.total_jobs === 0);
  const section = query.data?.charts.job_time;
  const data = section?.available ? section : null;
  const slowest = (data?.points ?? []).reduce((max, p) => Math.max(max, p.p95_seconds ?? 0), 0);
  const legend: LegendEntry[] = [
    { key: "p50", label: t("pleiades.cluster.charts.jobTime.p50"), swatch: "solid", token: "chart-1" },
    { key: "p95", label: t("pleiades.cluster.charts.jobTime.p95"), swatch: "dashed", token: "chart-2" },
    { key: "queue", label: t("pleiades.cluster.charts.jobTime.queue"), swatch: "dotted", token: "chart-3" },
  ];
  const config: ChartConfig = {
    p50_seconds: { label: legend[0].label, color: "var(--chart-1)" },
    p95_seconds: { label: legend[1].label, color: "var(--chart-2)" },
    queue_p95_seconds: { label: legend[2].label, color: "var(--chart-3)" },
  };
  return (
    <ChartCard
      id="job-time"
      title={t("pleiades.cluster.charts.jobTime.title")}
      subtitle={t("pleiades.cluster.charts.jobTime.subtitle", text)}
      status={status}
      emptyText={t("pleiades.cluster.charts.empty")}
      onRetry={() => void query.refetch()}
      legend={legend}
      alt={data ? t("pleiades.cluster.charts.jobTime.alt", { jobs: formats.number(data.total_jobs, 0), slowest: formats.seconds(slowest) }) : ""}
    >
      <ChartContainer config={config} className={CHART_CLASS}>
        <LineChart data={data?.points ?? []}>
          <CartesianGrid vertical={false} stroke="var(--border)" />
          <XAxis dataKey="t" {...AXIS} minTickGap={24} tickFormatter={(value: string) => formats.tick(range, value)} />
          <YAxis {...AXIS} width={56} tickFormatter={(v: number) => formats.seconds(v)} label={{ value: t("pleiades.cluster.charts.jobTime.axis"), angle: -90, position: "insideLeft" }} />
          <Tooltip content={({ active, payload }) => <JobTimeTip active={active} payload={payload} formats={formats} legend={legend} />} />
          <Line dataKey="p50_seconds" type="monotone" stroke="var(--color-p50_seconds)" strokeWidth={2} dot={{ r: 2 }} isAnimationActive={false} />
          <Line dataKey="p95_seconds" type="monotone" stroke="var(--color-p95_seconds)" strokeWidth={2} strokeDasharray="6 3" dot={false} isAnimationActive={false} />
          <Line dataKey="queue_p95_seconds" type="monotone" stroke="var(--color-queue_p95_seconds)" strokeWidth={2} strokeDasharray="2 4" dot={false} isAnimationActive={false} />
        </LineChart>
      </ChartContainer>
    </ChartCard>
  );
}

export function VramChart({ query }: { query: UseQueryResult<Overview, Error> }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const status = statusOf(query, (o) => o.charts.vram_per_worker, (d) => d.workers.length === 0);
  const section = query.data?.charts.vram_per_worker;
  const entries = section?.available ? section.workers : [];
  const bars = vramBars(entries);
  const used = entries.reduce((sum, e) => sum + e.used_gb, 0);
  const usable = entries.reduce((sum, e) => sum + e.usable_gb, 0);
  const legend: LegendEntry[] = [
    { key: "used", label: t("pleiades.cluster.charts.vram.used"), swatch: "bar", token: "chart-1" },
    { key: "free", label: t("pleiades.cluster.charts.vram.free"), swatch: "bar", token: "chart-2" },
  ];
  const config: ChartConfig = {
    used_gb: { label: legend[0].label, color: "var(--chart-1)" },
    free_gb: { label: legend[1].label, color: "var(--chart-2)" },
  };
  return (
    <ChartCard
      id="vram"
      title={t("pleiades.cluster.charts.vram.title")}
      subtitle={t("pleiades.cluster.charts.vram.subtitle")}
      status={status}
      emptyText={t("pleiades.cluster.charts.vram.empty")}
      onRetry={() => void query.refetch()}
      legend={legend}
      alt={t("pleiades.cluster.charts.vram.alt", { count: entries.length, used: formats.gigabytes(used), usable: formats.gigabytes(usable) })}
    >
      <ChartContainer config={config} className="aspect-auto w-full justify-start" style={{ height: Math.max(180, bars.length * 36 + 48) }}>
        <BarChart data={bars} layout="vertical" margin={{ left: 8 }}>
          <CartesianGrid horizontal={false} stroke="var(--border)" />
          <XAxis type="number" {...AXIS} tickFormatter={(v: number) => formats.gigabytes(v)} />
          <YAxis type="category" dataKey="name" {...AXIS} width={96} />
          <Tooltip content={({ active, payload }) => <VramTip active={active} payload={payload} formats={formats} legend={legend} usableLabel={t("pleiades.cluster.charts.vram.usable")} />} />
          <Bar dataKey="used_gb" stackId="vram" fill="var(--color-used_gb)" isAnimationActive={false} />
          <Bar dataKey="free_gb" stackId="vram" fill="var(--color-free_gb)" stroke="var(--color-free_gb)" strokeDasharray="3 2" fillOpacity={0.7} isAnimationActive={false} />
        </BarChart>
      </ChartContainer>
    </ChartCard>
  );
}

export function JobsByModelChart({ query, range }: ChartProps) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const text = useChartText(range);
  const status = statusOf(query, (o) => o.charts.jobs_by_model, (d) => d.total === 0);
  const section = query.data?.charts.jobs_by_model;
  const data = section?.available ? section : null;
  const bars = data ? modelBars(data.models, data.others, t("pleiades.cluster.charts.jobsByModel.others")) : [];
  const legend: LegendEntry[] = [{ key: "jobs", label: t("pleiades.cluster.charts.jobsByModel.series"), swatch: "bar", token: "chart-4" }];
  const config: ChartConfig = { count: { label: legend[0].label, color: "var(--chart-4)" } };
  const top = data?.models[0];
  return (
    <ChartCard
      id="jobs-by-model"
      title={t("pleiades.cluster.charts.jobsByModel.title")}
      subtitle={t("pleiades.cluster.charts.jobsByModel.subtitle", text)}
      status={status}
      emptyText={t("pleiades.cluster.charts.empty")}
      onRetry={() => void query.refetch()}
      legend={legend}
      alt={data && top ? t("pleiades.cluster.charts.jobsByModel.alt", { total: formats.number(data.total, 0), model: top.model, count: formats.number(top.count, 0) }) : ""}
    >
      <ChartContainer config={config} className="aspect-auto w-full justify-start" style={{ height: Math.max(180, bars.length * 32 + 48) }}>
        <BarChart data={bars} layout="vertical" margin={{ left: 8 }}>
          <CartesianGrid horizontal={false} stroke="var(--border)" />
          <XAxis type="number" {...AXIS} allowDecimals={false} tickFormatter={(v: number) => formats.compact(v)} />
          <YAxis type="category" dataKey="model" {...AXIS} width={112} />
          <Tooltip content={({ active, payload }) => <ModelTip active={active} payload={payload} legend={legend} formats={formats} />} />
          <Bar dataKey="count" fill="var(--color-count)" isAnimationActive={false} />
        </BarChart>
      </ChartContainer>
    </ChartCard>
  );
}
