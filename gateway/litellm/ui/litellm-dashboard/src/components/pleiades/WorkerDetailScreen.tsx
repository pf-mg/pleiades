"use client";
import { ArrowLeft, Plus } from "lucide-react";
import Link from "next/link";
import { parseAsString, parseAsStringLiteral, useQueryStates } from "nuqs";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { PleiadesApiError, usePleiadesQuery, useWorkerDetail } from "@/lib/pleiades/api";
import { WORKER_TABS, fleetHref, workerDisplayState, type WorkerTab } from "@/lib/pleiades/logic";
import type { Catalog, DetailWorker, WorkerDetail } from "@/lib/pleiades/types";
import { ADD_MODEL_FLAG } from "@/lib/pleiades/workerDetailLogic";
import AddModelPanel from "./AddModelPanel";
import { PauseIndicator } from "./PauseIndicator";
import { OwnerBadge, StateDot, VersionBadge, VramBar } from "./WorkerParts";
import WorkerActivityTab from "./WorkerActivityTab";
import WorkerErrorNote from "./WorkerErrorNote";
import WorkerMeasurementsTab from "./WorkerMeasurementsTab";
import WorkerModelsTab from "./WorkerModelsTab";
import WorkerSettingsTab from "./WorkerSettingsTab";
import { useNow } from "./useNow";
import { usePanelFormats } from "./usePanelFormats";

const DEFAULT_RUNTIMES = ["ollama"];

export const DETAIL_PARSERS = {
  tab: parseAsStringLiteral(WORKER_TABS).withDefault("models"),
  add: parseAsString,
  section: parseAsString,
};

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-sm">{children}</dd>
    </div>
  );
}

function Header({ worker, fetchedAt, addDisabled, onAdd }: { worker: DetailWorker; fetchedAt: number; addDisabled: boolean; onAdd: () => void }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const now = useNow(30_000);
  const gpus = worker.hardware.gpus ?? [];
  return (
    <header className="flex flex-col gap-4" data-testid="worker-header">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex flex-col gap-2">
          <h2 className="text-xl font-semibold">{worker.name}</h2>
          <div className="flex flex-wrap items-center gap-3">
            <StateDot state={workerDisplayState(worker)} />
            <OwnerBadge worker={worker} />
            <VersionBadge worker={{ agent_version: worker.agent.agent_version, update_state: worker.agent.update_state }} />
          </div>
          {worker.pause && (
            <div className="flex flex-col gap-1">
              <PauseIndicator pause={worker.pause} fetchedAt={fetchedAt} />
              <span className="text-xs text-muted-foreground">{t("pleiades.detail.pauseUntil", { when: formats.exact(worker.pause.paused_until) })}</span>
            </div>
          )}
        </div>
        <Button onClick={onAdd} disabled={addDisabled}>
          <Plus aria-hidden="true" />
          {t("pleiades.detail.addModel")}
        </Button>
      </div>
      <dl className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Fact label={t("pleiades.detail.gpus")}>
          {gpus.length === 0 ? (
            t("pleiades.fleet.noGpu")
          ) : (
            <ul className="flex flex-col gap-0.5">
              {gpus.map((gpu, index) => (
                <li key={`${gpu.name}-${index}`}>{t("pleiades.detail.gpuLine", { name: gpu.name, total: formats.gigabytes(gpu.vram_total_gb) })}</li>
              ))}
            </ul>
          )}
        </Fact>
        <Fact label={t("pleiades.detail.usableVram")}>
          <VramBar used={worker.vram.used_gb} total={worker.vram.usable_gb} label={t("pleiades.fleet.vramLabel", { worker: worker.name })} />
        </Fact>
        <Fact label={t("pleiades.detail.diskFree")}>
          {worker.disk_free_bytes === null ? t("pleiades.detail.unknown") : formats.gigabytes(worker.disk_free_bytes / 1024 ** 3)}
        </Fact>
        <Fact label={t("pleiades.detail.os")}>{worker.os ?? t("pleiades.detail.unknown")}</Fact>
        <Fact label={t("pleiades.cluster.heartbeat")}>
          {worker.last_heartbeat_at ? (
            <time dateTime={worker.last_heartbeat_at} title={formats.exact(worker.last_heartbeat_at)}>
              {formats.relative(worker.last_heartbeat_at, now)}
            </time>
          ) : (
            t("pleiades.fleet.never")
          )}
        </Fact>
      </dl>
    </header>
  );
}

function NotFound() {
  const { t } = useTranslation();
  return (
    <div className="flex flex-col items-start gap-3 rounded-lg border border-dashed p-8" data-testid="worker-not-found">
      <h2 className="text-lg font-semibold">{t("pleiades.detail.notFound.title")}</h2>
      <p className="text-sm text-muted-foreground">{t("pleiades.detail.notFound.text")}</p>
      <Link href={fleetHref()} className="inline-flex items-center gap-1 text-sm underline">
        <ArrowLeft aria-hidden="true" className="size-4" />
        {t("pleiades.detail.backToList")}
      </Link>
    </div>
  );
}

function Loaded({ workerId, data, fetchedAt, runtimes, catalog, onLeave }: { workerId: string; data: WorkerDetail; fetchedAt: number; runtimes: string[]; catalog: Catalog | undefined; onLeave: () => void }) {
  const { t } = useTranslation();
  const [params, setParams] = useQueryStates(DETAIL_PARSERS);
  const adding = params.add === ADD_MODEL_FLAG;
  const revoked = data.worker.state === "revoked";
  const pushing = data.active_push !== null;
  return (
    <>
      <Link href={fleetHref()} className="inline-flex w-fit items-center gap-1 text-sm underline">
        <ArrowLeft aria-hidden="true" className="size-4" />
        {t("pleiades.detail.backToList")}
      </Link>
      <Header worker={data.worker} fetchedAt={fetchedAt} addDisabled={revoked || pushing || adding} onAdd={() => void setParams({ add: ADD_MODEL_FLAG, tab: "models" })} />
      {adding && !revoked && <AddModelPanel workerId={workerId} detail={data} runtimes={runtimes} catalog={catalog} onClose={() => void setParams({ add: null })} />}
      <Tabs value={params.tab} onValueChange={(value) => void setParams({ tab: value === "models" ? null : (value as WorkerTab) })}>
        <TabsList>
          {WORKER_TABS.map((tab) => (
            <TabsTrigger key={tab} value={tab}>
              {t(`pleiades.detail.tabs.${tab}`)}
            </TabsTrigger>
          ))}
        </TabsList>
        <TabsContent value="models">
          <WorkerModelsTab workerId={workerId} data={data} runtimes={runtimes} showPush={!adding} />
        </TabsContent>
        <TabsContent value="measurements">
          <WorkerMeasurementsTab workerId={workerId} data={data} />
        </TabsContent>
        <TabsContent value="activity">
          <WorkerActivityTab data={data} />
        </TabsContent>
        <TabsContent value="settings">
          <WorkerSettingsTab data={data} fetchedAt={fetchedAt} onRemoved={onLeave} />
        </TabsContent>
      </Tabs>
    </>
  );
}

export default function WorkerDetailScreen({ workerId, onLeave }: { workerId: string; onLeave: () => void }) {
  const { t } = useTranslation();
  const detail = useWorkerDetail(workerId);
  const catalog = usePleiadesQuery<Catalog>("/pleiades/admin/models");
  if (detail.isPending) {
    return (
      <div className="flex flex-col gap-3" data-testid="detail-loading" aria-busy="true">
        <Skeleton className="h-10" />
        <Skeleton className="h-24" />
        <Skeleton className="h-48" />
      </div>
    );
  }
  if (detail.isError) {
    const missing = detail.error instanceof PleiadesApiError && (detail.error.code === "worker_not_found" || detail.error.status === 404);
    if (missing) return <NotFound />;
    return (
      <div className="flex flex-col items-start gap-2">
        <WorkerErrorNote error={detail.error} />
        <Button variant="outline" size="sm" onClick={() => void detail.refetch()}>
          {t("pleiades.common.retry")}
        </Button>
      </div>
    );
  }
  const runtimes = catalog.data?.runtimes.length ? catalog.data.runtimes : DEFAULT_RUNTIMES;
  return <Loaded workerId={workerId} data={detail.data} fetchedAt={detail.dataUpdatedAt} runtimes={runtimes} catalog={catalog.data} onLeave={onLeave} />;
}

