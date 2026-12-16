"use client";

import type { ParseKeys } from "i18next";
import { useTranslation } from "react-i18next";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { usePleiadesQuery } from "@/lib/pleiades/api";
import { loadPercent, vramSummary } from "@/lib/pleiades/logic";
import { Alert, AlertDescription } from "@/components/ui/alert";
import type { Cluster, Health, Job, Worker } from "@/lib/pleiades/types";
import { QueryBoundary, Section, StateBadge, useDateFormat, useNumberFormat } from "./PleiadesShared";

function ClusterDiagram({ cluster }: { cluster: Cluster }) {
  const { t } = useTranslation();
  return (
    <div role="img" aria-label={t("pleiades.cluster.diagramLabel")} className="flex flex-col items-center gap-3">
      <div className="rounded-md border border-border bg-card px-4 py-2 text-sm font-semibold">
        {t("pleiades.cluster.gateway")}
      </div>
      <div className="h-4 w-px bg-border" />
      <div className="flex flex-wrap justify-center gap-4">
        {cluster.workers.map((worker) => (
          <div key={worker.id} className="flex min-w-44 flex-col gap-2 rounded-md border border-border p-3" data-testid="diagram-worker">
            <div className="flex items-center justify-between gap-2 text-sm font-medium">
              <span>{worker.name}</span>
              <StateBadge group="workerState" state={worker.state} />
            </div>
            <div className="flex flex-wrap gap-1">
              {worker.models.length === 0 && <span className="text-xs text-muted-foreground">{t("pleiades.cluster.noModels")}</span>}
              {worker.models.map((m) => (
                <span
                  key={`${m.model}/${m.runtime}`}
                  className={`rounded border px-1.5 py-0.5 text-xs ${m.loaded ? "border-primary" : "border-border text-muted-foreground"}`}
                >
                  {m.model}
                </span>
              ))}
            </div>
          </div>
        ))}
        {cluster.upstreams.map((upstream) => (
          <div key={upstream.name} className="flex min-w-44 flex-col gap-1 rounded-md border border-dashed border-border p-3" data-testid="diagram-upstream">
            <span className="text-sm font-medium">{upstream.name}</span>
            <span className="text-xs text-muted-foreground">{t("pleiades.cluster.noGpu")}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function WorkersTable({ workers }: { workers: Worker[] }) {
  const { t } = useTranslation();
  const number = useNumberFormat();
  const date = useDateFormat();
  if (workers.length === 0) return <p className="text-sm text-muted-foreground">{t("pleiades.cluster.noWorkers")}</p>;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>{t("pleiades.common.name")}</TableHead>
          <TableHead>{t("pleiades.common.state")}</TableHead>
          <TableHead>{t("pleiades.cluster.hardware")}</TableHead>
          <TableHead>{t("pleiades.cluster.gpus")}</TableHead>
          <TableHead>{t("pleiades.cluster.models")}</TableHead>
          <TableHead>{t("pleiades.cluster.load")}</TableHead>
          <TableHead>{t("pleiades.cluster.heartbeat")}</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {workers.map((worker) => {
          const vram = vramSummary(worker.hardware);
          const percent = loadPercent(worker.active_jobs, worker.capacity);
          return (
            <TableRow key={worker.id}>
              <TableCell>
                <div className="font-medium">{worker.name}</div>
                <div className="text-xs text-muted-foreground">
                  {worker.owner_email
                    ? t("pleiades.cluster.personal", { owner: worker.owner_email, sharing: t(`pleiades.sharing.${worker.sharing}` as ParseKeys) })
                    : t("pleiades.cluster.shared")}
                </div>
              </TableCell>
              <TableCell>
                <StateBadge group="workerState" state={worker.state} />
              </TableCell>
              <TableCell className="text-xs">
                {worker.os ?? "-"}
                <br />
                {t("pleiades.cluster.cpuRam", { cpu: number(worker.hardware.cpu_threads), ram: number(worker.hardware.ram_total_gb) })}
              </TableCell>
              <TableCell className="text-xs">
                {(worker.hardware.gpus ?? []).length === 0 && "-"}
                {(worker.hardware.gpus ?? []).map((gpu, index) => (
                  <div key={`${gpu.name}-${index}`}>
                    {gpu.name}: {t("pleiades.cluster.vram", { free: number(gpu.vram_free_gb), total: number(gpu.vram_total_gb) })}
                  </div>
                ))}
                {(worker.hardware.gpus ?? []).length > 1 && (
                  <div className="font-medium">{t("pleiades.cluster.vramTotal", { free: number(vram.free), total: number(vram.total) })}</div>
                )}
              </TableCell>
              <TableCell className="text-xs">
                {worker.models.map((m) => (
                  <div key={`${m.model}/${m.runtime}`}>
                    {m.model} ({m.runtime}) {m.loaded ? t("pleiades.cluster.loaded") : ""}
                  </div>
                ))}
              </TableCell>
              <TableCell>
                <div className="text-sm">{t("pleiades.cluster.jobs", { active: worker.active_jobs, capacity: worker.capacity })}</div>
                <div
                  role="progressbar"
                  aria-label={t("pleiades.cluster.load")}
                  aria-valuenow={percent}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  className="mt-1 h-1.5 w-24 rounded bg-muted"
                >
                  <div className="h-full rounded bg-primary" style={{ width: `${percent}%` }} />
                </div>
                <div className="mt-1 text-xs text-muted-foreground">
                  {t("pleiades.cluster.free", { count: Math.max(0, worker.capacity - worker.active_jobs) })}
                </div>
              </TableCell>
              <TableCell className="text-xs">{date(worker.last_heartbeat_at)}</TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}

function UpstreamsTable({ cluster }: { cluster: Cluster }) {
  const { t } = useTranslation();
  if (cluster.upstreams.length === 0) return <p className="text-sm text-muted-foreground">{t("pleiades.cluster.noUpstreams")}</p>;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>{t("pleiades.common.name")}</TableHead>
          <TableHead>{t("pleiades.cluster.provider")}</TableHead>
          <TableHead>{t("pleiades.cluster.host")}</TableHead>
          <TableHead>{t("pleiades.cluster.concurrencyLimit")}</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {cluster.upstreams.map((upstream) => (
          <TableRow key={`${upstream.name}/${upstream.model}`}>
            <TableCell>{upstream.name}</TableCell>
            <TableCell>{upstream.provider || "-"}</TableCell>
            <TableCell>{upstream.host ?? "-"}</TableCell>
            <TableCell>{upstream.max_concurrency ?? t("pleiades.cluster.noLimit")}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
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

function Summary({ cluster }: { cluster: Cluster }) {
  const { t } = useTranslation();
  const number = useNumberFormat();
  const online = cluster.workers.filter((w) => w.state === "online").length;
  const free = cluster.workers.reduce((sum, w) => sum + vramSummary(w.hardware).free, 0);
  const active = cluster.workers.reduce((sum, w) => sum + w.active_jobs, 0);
  const capacity = cluster.workers.reduce((sum, w) => sum + w.capacity, 0);
  const cards = [
    [t("pleiades.cluster.summary.workers"), `${online}/${cluster.workers.length}`],
    [t("pleiades.cluster.summary.freeVram"), `${number(free)} GB`],
    [t("pleiades.cluster.summary.jobs"), `${active}/${capacity}`],
  ];
  return (
    <div className="grid gap-3 sm:grid-cols-3">
      {cards.map(([label, value]) => (
        <div key={label} className="rounded-md border border-border p-3">
          <div className="text-xs text-muted-foreground">{label}</div>
          <div className="text-xl font-semibold">{value}</div>
        </div>
      ))}
    </div>
  );
}

function CertificateWarning() {
  const { t } = useTranslation();
  const date = useDateFormat();
  const health = usePleiadesQuery<Health>("/pleiades/admin/health", { refetchSeconds: 300 });
  const certificate = health.data?.certificate;
  if (!certificate?.warn) return null;
  return (
    <Alert variant="destructive" role="alert">
      <AlertDescription>
        {certificate.days_left < 0
          ? t("pleiades.health.certificateExpired", { date: date(certificate.expires_at) })
          : t("pleiades.health.certificateExpiring", { count: certificate.days_left, date: date(certificate.expires_at) })}
      </AlertDescription>
    </Alert>
  );
}

export default function ClusterScreen() {
  const { t } = useTranslation();
  const cluster = usePleiadesQuery<Cluster>("/pleiades/admin/cluster", { refetchSeconds: 15 });
  const jobs = usePleiadesQuery<{ jobs: Job[] }>("/pleiades/admin/jobs?limit=20", { refetchSeconds: 15 });
  return (
    <>
      <CertificateWarning />
      <QueryBoundary query={cluster}>
        {(data) => (
          <>
            <Summary cluster={data} />
            <Section id="cluster-diagram" title={t("pleiades.cluster.diagram")}>
              <ClusterDiagram cluster={data} />
            </Section>
            <Section id="cluster-workers" title={t("pleiades.cluster.workers")}>
              <WorkersTable workers={data.workers} />
            </Section>
            <Section id="cluster-upstreams" title={t("pleiades.cluster.upstreams")}>
              <UpstreamsTable cluster={data} />
            </Section>
          </>
        )}
      </QueryBoundary>
      <Section id="cluster-jobs" title={t("pleiades.cluster.latestJobs")}>
        <QueryBoundary query={jobs}>{(data) => <JobsTable jobs={data.jobs} />}</QueryBoundary>
      </Section>
    </>
  );
}
