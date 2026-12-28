"use client";
import { ChevronDown, ServerOff } from "lucide-react";
import Link from "next/link";
import { parseAsBoolean, parseAsStringLiteral, useQueryState } from "nuqs";
import { useSyncExternalStore, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useOverviewCharts, useOverviewLive, usePleiadesQuery } from "@/lib/pleiades/api";
import { DEFAULT_OVERVIEW_RANGE, OVERVIEW_RANGES, workerDisplayState, workerHref } from "@/lib/pleiades/logic";
import type { Cluster, Job, OverviewRange } from "@/lib/pleiades/types";
import AddWorkerButton from "./AddWorkerDialog";
import { AlertList, SummaryCards } from "./ClusterCards";
import { JobTimeChart, JobsByModelChart, RequestsChart, VramChart } from "./ClusterCharts";
import { ErrorNote, QueryBoundary, StateBadge, useDateFormat } from "./PleiadesShared";
import { ModelChips, StateDot } from "./WorkerParts";

const RANGE_PARSER = parseAsStringLiteral(OVERVIEW_RANGES).withDefault(DEFAULT_OVERVIEW_RANGE);
const WIDE_QUERY = "(min-width: 1280px)";

const subscribeWide = (notify: () => void) => {
  if (typeof window.matchMedia !== "function") return () => undefined;
  const media = window.matchMedia(WIDE_QUERY);
  media.addEventListener("change", notify);
  return () => media.removeEventListener("change", notify);
};
const wideSnapshot = () => typeof window.matchMedia === "function" && window.matchMedia(WIDE_QUERY).matches;

function useSectionOpen(key: string, defaultOpen: boolean): [boolean, (open: boolean) => void] {
  const [stored, setStored] = useQueryState(key, parseAsBoolean);
  return [stored ?? defaultOpen, (open) => void setStored(open)];
}

function RangePicker({ value, onChange }: { value: OverviewRange; onChange: (range: OverviewRange) => void }) {
  const { t } = useTranslation();
  return (
    <div role="group" aria-label={t("pleiades.cluster.range.label")} className="flex gap-2">
      {OVERVIEW_RANGES.map((range) => (
        <Button key={range} size="sm" variant={range === value ? "default" : "outline"} aria-pressed={range === value} onClick={() => onChange(range)}>
          {t(`pleiades.cluster.range.${range}`)}
        </Button>
      ))}
    </div>
  );
}

function CollapsibleSection({ id, title, open, onOpenChange, children }: { id: string; title: string; open: boolean; onOpenChange: (open: boolean) => void; children: ReactNode }) {
  return (
    <Collapsible open={open} onOpenChange={onOpenChange} className="flex flex-col gap-3">
      <h2 id={id} className="text-lg font-semibold text-foreground">
        <CollapsibleTrigger className="inline-flex items-center gap-2 rounded-md outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
          <ChevronDown aria-hidden="true" className={`size-4 transition-transform ${open ? "" : "-rotate-90"}`} />
          {title}
        </CollapsibleTrigger>
      </h2>
      <CollapsibleContent>{children}</CollapsibleContent>
    </Collapsible>
  );
}

function Topology({ cluster }: { cluster: Cluster }) {
  const { t } = useTranslation();
  return (
    <div role="img" aria-label={t("pleiades.cluster.diagramLabel")} className="flex max-h-[220px] flex-col items-center gap-2 overflow-auto">
      <div className="rounded-md border border-border bg-card px-4 py-1.5 text-sm font-semibold">{t("pleiades.cluster.gateway")}</div>
      <div className="h-3 w-px bg-border" />
      <div className="flex flex-wrap justify-center gap-3">
        {cluster.workers.map((worker) => (
          <div key={worker.id} className="flex min-w-44 flex-col gap-1.5 rounded-md border border-border p-2" data-testid="diagram-worker">
            <Link href={workerHref(worker.id)} className="text-sm font-medium underline">
              {worker.name}
            </Link>
            <StateDot state={workerDisplayState(worker)} />
            <ModelChips models={[...new Set(worker.models.map((m) => m.model))]} visible={3} />
          </div>
        ))}
        {cluster.upstreams.map((upstream) => (
          <div key={`${upstream.name}/${upstream.model}`} className="flex min-w-44 flex-col gap-1 rounded-md border border-dashed border-border p-2" data-testid="diagram-upstream">
            <span className="text-sm font-medium">{upstream.name}</span>
            <span className="text-xs text-muted-foreground">{t("pleiades.cluster.noGpu")}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function JobsTable({ jobs }: { jobs: Job[] }) {
  const { t } = useTranslation();
  const date = useDateFormat();
  if (jobs.length === 0) return <p className="text-sm text-muted-foreground">{t("pleiades.cluster.noJobs")}</p>;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>{t("pleiades.common.model")}</TableHead>
          <TableHead>{t("pleiades.common.user")}</TableHead>
          <TableHead>{t("pleiades.common.state")}</TableHead>
          <TableHead>{t("pleiades.cluster.attempt")}</TableHead>
          <TableHead>{t("pleiades.common.created")}</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {jobs.map((job) => (
          <TableRow key={job.id}>
            <TableCell>{job.model}</TableCell>
            <TableCell>{job.email}</TableCell>
            <TableCell>
              <StateBadge group="jobState" state={job.state} />
              {job.error_code && <span className="ml-1 text-xs text-muted-foreground">{job.error_code}</span>}
            </TableCell>
            <TableCell>{job.attempt}</TableCell>
            <TableCell className="text-xs">{date(job.created_at)}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function LatestJobs() {
  const jobs = usePleiadesQuery<{ jobs: Job[] }>("/pleiades/admin/jobs?limit=10", { refetchSeconds: 15 });
  return <QueryBoundary query={jobs}>{(data) => <JobsTable jobs={data.jobs} />}</QueryBoundary>;
}

function ClusterContent({ cluster }: { cluster: Cluster }) {
  const { t } = useTranslation();
  const [range, setRange] = useQueryState("range", RANGE_PARSER);
  const live = useOverviewLive(range);
  const charts = useOverviewCharts(range);
  const wide = useSyncExternalStore(subscribeWide, wideSnapshot, () => false);
  const [topologyOpen, setTopologyOpen] = useSectionOpen("topology", wide);
  const [jobsOpen, setJobsOpen] = useSectionOpen("jobs", false);
  return (
    <>
      <RangePicker value={range} onChange={(next) => void setRange(next)} />
      <SummaryCards query={live} />
      <section aria-labelledby="cluster-alerts" className="flex flex-col gap-3">
        <h2 id="cluster-alerts" className="text-lg font-semibold text-foreground">
          {t("pleiades.cluster.alerts.title")}
        </h2>
        <AlertList query={live} />
      </section>
      <section aria-labelledby="cluster-charts" className="flex flex-col gap-3">
        <h2 id="cluster-charts" className="text-lg font-semibold text-foreground">
          {t("pleiades.cluster.charts.title")}
        </h2>
        <div className="grid gap-4 lg:grid-cols-2">
          <RequestsChart query={charts} range={range} />
          <JobTimeChart query={charts} range={range} />
          <VramChart query={live} />
          <JobsByModelChart query={charts} range={range} />
        </div>
      </section>
      <CollapsibleSection id="cluster-diagram" title={t("pleiades.cluster.diagram")} open={topologyOpen} onOpenChange={setTopologyOpen}>
        <Topology cluster={cluster} />
      </CollapsibleSection>
      <CollapsibleSection id="cluster-jobs" title={t("pleiades.cluster.latestJobs")} open={jobsOpen} onOpenChange={setJobsOpen}>
        <LatestJobs />
      </CollapsibleSection>
    </>
  );
}

function ClusterSkeleton() {
  return (
    <div className="flex flex-col gap-6" data-testid="cluster-loading" aria-busy="true">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {[0, 1, 2, 3, 4].map((index) => (
          <Skeleton key={index} className="min-h-28" />
        ))}
      </div>
      <Skeleton className="h-24" />
      <div className="grid gap-4 lg:grid-cols-2">
        {[0, 1, 2, 3].map((index) => (
          <Skeleton key={index} className="h-72" />
        ))}
      </div>
    </div>
  );
}

function EmptyFleet() {
  const { t } = useTranslation();
  return (
    <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed p-10 text-center" data-testid="empty-fleet">
      <ServerOff aria-hidden="true" className="size-8 text-muted-foreground" />
      <h2 className="text-lg font-semibold">{t("pleiades.cluster.empty.title")}</h2>
      <p className="max-w-md text-sm text-muted-foreground">{t("pleiades.cluster.empty.text")}</p>
      <AddWorkerButton />
    </div>
  );
}

export default function ClusterScreen() {
  const { t } = useTranslation();
  const cluster = usePleiadesQuery<Cluster>("/pleiades/admin/cluster", { refetchSeconds: 15 });
  if (cluster.isPending) return <ClusterSkeleton />;
  if (cluster.isError) {
    return (
      <div className="flex flex-col items-start gap-2">
        <ErrorNote error={cluster.error} />
        <Button variant="outline" size="sm" onClick={() => void cluster.refetch()}>
          {t("pleiades.common.retry")}
        </Button>
      </div>
    );
  }
  if (cluster.data.workers.length === 0) return <EmptyFleet />;
  return <ClusterContent cluster={cluster.data} />;
}
