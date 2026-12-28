"use client";
import type { UseQueryResult } from "@tanstack/react-query";
import { CircleCheck, CircleAlert, Info, TriangleAlert } from "lucide-react";
import type { ParseKeys } from "i18next";
import Link from "next/link";
import { useTranslation } from "react-i18next";
import { Skeleton } from "@/components/ui/skeleton";
import { alertHref, alertTitle, fleetHref, ratioPercent, visibleAlerts } from "@/lib/pleiades/logic";
import type { Available, Overview } from "@/lib/pleiades/types";
import { Button } from "@/components/ui/button";
import { ErrorNote } from "./PleiadesShared";
import { useNow } from "./useNow";
import { usePanelFormats } from "./usePanelFormats";

export const CARD_IDS = ["workers", "vram", "jobs", "outdated", "error_rate"] as const;

function CardFrame({ id, label, children }: { id: string; label: string; children: React.ReactNode }) {
  return (
    <div data-testid={`card-${id}`} className="flex min-h-28 flex-col gap-1 rounded-lg border bg-card p-4 text-card-foreground">
      <div className="text-xs font-medium text-muted-foreground">{label}</div>
      {children}
    </div>
  );
}

function Unavailable() {
  const { t } = useTranslation();
  return <p className="text-sm text-muted-foreground">{t("pleiades.cluster.cards.unavailable")}</p>;
}

function Figure({ children }: { children: React.ReactNode }) {
  return <div className="text-2xl font-semibold">{children}</div>;
}

function Sub({ children }: { children: React.ReactNode }) {
  return <div className="text-xs text-muted-foreground">{children}</div>;
}

function ready<T>(section: Available<T>): (T & { available: true }) | null {
  return section.available ? section : null;
}

function ErrorRateBody({ rate, failed, ended }: { rate: number | null; failed: number; ended: number }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  if (rate === null) return <Figure>{t("pleiades.cluster.cards.noJobs")}</Figure>;
  return (
    <>
      <Figure>{formats.percent(rate)}</Figure>
      <Sub>{t("pleiades.cluster.cards.errorRateSub", { count: ended, failed: formats.number(failed, 0) })}</Sub>
    </>
  );
}

export function SummaryCards({ query }: { query: UseQueryResult<Overview, Error> }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  if (query.isPending) {
    return (
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5" data-testid="cards-loading" aria-busy="true">
        {CARD_IDS.map((id) => (
          <Skeleton key={id} className="min-h-28" />
        ))}
      </div>
    );
  }
  if (query.isError) {
    return (
      <div className="flex flex-col items-start gap-2">
        <ErrorNote error={query.error} />
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
          {t("pleiades.common.retry")}
        </Button>
      </div>
    );
  }
  const { cards } = query.data;
  const workers = ready(cards.workers);
  const vram = ready(cards.vram);
  const jobs = ready(cards.jobs);
  const outdated = ready(cards.outdated);
  const errors = ready(cards.error_rate);
  const ended = errors ? errors.done + errors.failed : 0;
  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
      <CardFrame id="workers" label={t("pleiades.cluster.cards.workers")}>
        {workers ? (
          <>
            <Figure>{t("pleiades.cluster.cards.workersValue", { online: formats.number(workers.online, 0), total: formats.number(workers.total, 0) })}</Figure>
            <Sub>{t("pleiades.cluster.cards.workersSub", { offline: formats.number(workers.offline, 0), paused: formats.number(workers.timed_paused, 0) })}</Sub>
          </>
        ) : (
          <Unavailable />
        )}
      </CardFrame>
      <CardFrame id="vram" label={t("pleiades.cluster.cards.vram")}>
        {vram ? (
          <>
            <Figure>{t("pleiades.cluster.cards.vramValue", { used: formats.gigabytes(vram.used_gb), usable: formats.gigabytes(vram.usable_gb) })}</Figure>
            {vram.percent === null ? (
              <Sub>{t("pleiades.cluster.cards.vramNone")}</Sub>
            ) : (
              <>
                <div
                  role="progressbar"
                  aria-label={t("pleiades.cluster.cards.vram")}
                  aria-valuenow={Math.round(vram.percent)}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  className="h-1.5 rounded bg-muted"
                >
                  <div className="h-full rounded bg-chart-2" style={{ width: `${ratioPercent(vram.used_gb, vram.usable_gb)}%` }} />
                </div>
                <Sub>{t("pleiades.cluster.cards.vramPercent", { percent: formats.percent(vram.percent / 100, 0) })}</Sub>
              </>
            )}
          </>
        ) : (
          <Unavailable />
        )}
      </CardFrame>
      <CardFrame id="jobs" label={t("pleiades.cluster.cards.jobs")}>
        {jobs ? (
          <>
            <Figure>{t("pleiades.cluster.cards.jobsRunning", { count: jobs.running })}</Figure>
            <Sub>{t("pleiades.cluster.cards.jobsQueued", { count: jobs.queued })}</Sub>
          </>
        ) : (
          <Unavailable />
        )}
      </CardFrame>
      <CardFrame id="outdated" label={t("pleiades.cluster.cards.outdated")}>
        {outdated ? (
          <>
            <Figure>{formats.number(outdated.count, 0)}</Figure>
            <Link href={fleetHref({ outdated: "true" })} className="text-xs underline">
              {t("pleiades.cluster.cards.outdatedLink")}
            </Link>
          </>
        ) : (
          <Unavailable />
        )}
      </CardFrame>
      <CardFrame id="error_rate" label={t("pleiades.cluster.cards.errorRate")}>
        {errors ? <ErrorRateBody rate={errors.rate} failed={errors.failed} ended={ended} /> : <Unavailable />}
      </CardFrame>
    </div>
  );
}

const SEVERITY_ICON = { critical: CircleAlert, warning: TriangleAlert, info: Info } as const;

export function AlertList({ query }: { query: UseQueryResult<Overview, Error> }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const now = useNow(30_000);
  if (query.isPending) return <Skeleton className="h-24" data-testid="alerts-loading" />;
  if (query.isError) return null;
  const alerts = visibleAlerts(query.data.alerts);
  if (alerts.length === 0) {
    return (
      <p className="flex items-center gap-2 text-sm text-muted-foreground" data-testid="no-alerts">
        <CircleCheck aria-hidden="true" className="size-4" />
        {t("pleiades.cluster.alerts.none")}
      </p>
    );
  }
  return (
    <ul className="flex flex-col divide-y rounded-lg border bg-card text-card-foreground" aria-label={t("pleiades.cluster.alerts.title")}>
      {alerts.map((alert) => {
        const Icon = SEVERITY_ICON[alert.severity];
        const href = alertHref(alert);
        const parts = alertTitle(alert);
        const title = t(parts.key as ParseKeys, {
          ...parts.values,
          ...(parts.waitSeconds === undefined ? {} : { wait: formats.duration(parts.waitSeconds) }),
        });
        return (
          <li key={`${alert.kind}-${alert.worker_id ?? ""}-${alert.model ?? ""}-${alert.at}`} className="flex flex-wrap items-center gap-3 px-3 py-2 text-sm" data-testid="alert-item">
            <span className="inline-flex w-24 items-center gap-1 text-xs font-medium">
              <Icon aria-hidden="true" className="size-4" />
              {t(`pleiades.cluster.alerts.severity.${alert.severity}` as ParseKeys)}
            </span>
            <span className="min-w-0 flex-1">{title}</span>
            <time dateTime={alert.at} title={formats.exact(alert.at)} className="text-xs text-muted-foreground">
              {formats.relative(alert.at, now)}
            </time>
            {href && (
              <Link href={href} aria-label={t("pleiades.cluster.alerts.openLabel", { title })} className="text-xs underline">
                {t("pleiades.cluster.alerts.open")}
              </Link>
            )}
          </li>
        );
      })}
    </ul>
  );
}
