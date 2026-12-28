"use client";
import { ArrowDown, ArrowUp, MoreHorizontal, Users } from "lucide-react";
import Link from "next/link";
import { parseAsBoolean, parseAsString, parseAsStringLiteral, useQueryStates } from "nuqs";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuSub, DropdownMenuSubContent, DropdownMenuSubTrigger, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { usePleiadesChange, usePleiadesQuery } from "@/lib/pleiades/api";
import { PAUSE_DURATIONS, ariaSort, gpuSummary, loadedModels, pauseRemaining, toWorkerListRow, workerDisplayState, workerHref, workerPausePath, workerResumePath } from "@/lib/pleiades/logic";
import type { Cluster, Worker } from "@/lib/pleiades/types";
import AddWorkerButton from "./AddWorkerDialog";
import { FIELD_CLASS, ErrorNote } from "./PleiadesShared";
import { GatewayErrorNote } from "./QuotaParts";
import { useNow } from "./useNow";
import { usePanelFormats } from "./usePanelFormats";
import { PauseIndicator } from "./PauseIndicator";
import { ModelChips, OwnerBadge, PushProgress, StateDot, VersionBadge, VramBar } from "./WorkerParts";
import { DEFAULT_QUERY, OWNERSHIP_FILTERS, SORT_KEYS, STATE_FILTERS, defaultOrder, hasActiveFilters, selectWorkers, type OwnershipFilter, type SortKey, type StateFilter, type WorkerListQuery } from "./workerListSelectors";

const ORDERS = ["asc", "desc"] as const;

export const LIST_PARSERS = {
  q: parseAsString.withDefault(DEFAULT_QUERY.search),
  state: parseAsStringLiteral(STATE_FILTERS).withDefault(DEFAULT_QUERY.state),
  ownership: parseAsStringLiteral(OWNERSHIP_FILTERS).withDefault(DEFAULT_QUERY.ownership),
  outdated: parseAsBoolean.withDefault(DEFAULT_QUERY.outdatedOnly),
  sort: parseAsStringLiteral(SORT_KEYS).withDefault(DEFAULT_QUERY.sort),
  order: parseAsStringLiteral(ORDERS),
};

function SortHead({ column, query, onSort, children }: { column: SortKey; query: WorkerListQuery; onSort: (column: SortKey) => void; children: string }) {
  const { t } = useTranslation();
  const active = query.sort === column;
  const order = query.order ?? defaultOrder(query.sort);
  return (
    <TableHead aria-sort={ariaSort(active, order)}>
      <button type="button" className="inline-flex items-center gap-1" aria-label={t("pleiades.fleet.sortBy", { column: children })} onClick={() => onSort(column)}>
        {children}
        {active && (order === "asc" ? <ArrowUp aria-hidden="true" className="size-3" /> : <ArrowDown aria-hidden="true" className="size-3" />)}
      </button>
    </TableHead>
  );
}

interface RowActionsProps {
  worker: Worker;
  fetchedAt: number;
  busy: boolean;
  onPause: (worker: Worker, seconds: number) => void;
  onResume: (worker: Worker) => void;
}

function RowActions({ worker, fetchedAt, busy, onPause, onResume }: RowActionsProps) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const now = useNow(1000);
  const [confirming, setConfirming] = useState(false);
  const revoked = worker.state === "revoked";
  const remaining = worker.pause ? pauseRemaining(worker.pause.remaining_seconds, fetchedAt, Math.max(now, fetchedAt)) : 0;
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger render={<Button variant="ghost" size="icon-sm" aria-label={t("pleiades.fleet.actionsFor", { worker: worker.name })} />}>
          <MoreHorizontal aria-hidden="true" />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem render={<Link href={workerHref(worker.id)} />}>{t("pleiades.fleet.actions.open")}</DropdownMenuItem>
          {!revoked && <DropdownMenuItem render={<Link href={workerHref(worker.id, { tab: "models", add: true })} />}>{t("pleiades.fleet.actions.addModel")}</DropdownMenuItem>}
          {!revoked && <DropdownMenuSeparator />}
          {worker.pause && (
            <DropdownMenuItem disabled={busy} onClick={() => setConfirming(true)}>
              {t("pleiades.fleet.actions.endPause")}
            </DropdownMenuItem>
          )}
          {!worker.pause && !revoked && (
            <DropdownMenuSub>
              <DropdownMenuSubTrigger>{t("pleiades.fleet.actions.pause")}</DropdownMenuSubTrigger>
              <DropdownMenuSubContent>
                {PAUSE_DURATIONS.map((seconds) => (
                  <DropdownMenuItem key={seconds} disabled={busy} onClick={() => onPause(worker, seconds)}>
                    {t("pleiades.fleet.actions.pauseFor", { time: formats.duration(seconds) })}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuSubContent>
            </DropdownMenuSub>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t("pleiades.fleet.endPause.title", { worker: worker.name })}</AlertDialogTitle>
            <AlertDialogDescription>{t("pleiades.fleet.endPause.text", { worker: worker.name, time: formats.duration(remaining) })}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t("pleiades.common.cancel")}</AlertDialogCancel>
            <AlertDialogAction onClick={() => onResume(worker)}>{t("pleiades.fleet.endPause.confirm")}</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}

function GpuName({ gpus }: { gpus: readonly { name: string }[] }) {
  const { t } = useTranslation();
  const gpu = gpuSummary(gpus);
  if (gpu.name === null) return <>{t("pleiades.fleet.noGpu")}</>;
  if (gpu.more === 0) return <>{gpu.name}</>;
  return <>{t("pleiades.fleet.gpuMore", { name: gpu.name, count: gpu.more })}</>;
}

function WorkerRow({ worker, fetchedAt, now, busy, onPause, onResume }: RowActionsProps & { now: number }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const gpus = worker.hardware.gpus ?? [];
  return (
    <TableRow data-testid="worker-row">
      <TableCell>
        <div className="flex flex-col gap-1">
          <StateDot state={workerDisplayState(worker)} />
          {worker.pause && <PauseIndicator pause={worker.pause} fetchedAt={fetchedAt} />}
        </div>
      </TableCell>
      <TableCell>
        <Link href={workerHref(worker.id)} className="font-medium underline">
          {worker.name}
        </Link>
      </TableCell>
      <TableCell>
        <OwnerBadge worker={worker} />
      </TableCell>
      <TableCell>
        <div className="flex flex-col gap-1">
          <span className="text-xs">
            <GpuName gpus={gpus} />
          </span>
          <VramBar used={worker.vram.used_gb} total={worker.vram.total_gb} label={t("pleiades.fleet.vramLabel", { worker: worker.name })} />
        </div>
      </TableCell>
      <TableCell>
        <div className="flex flex-col gap-1">
          <ModelChips models={loadedModels(worker)} visible={2} />
          {worker.active_push && <PushProgress push={worker.active_push} />}
        </div>
      </TableCell>
      <TableCell>
        <VersionBadge worker={worker} />
      </TableCell>
      <TableCell className="text-xs">
        {worker.last_heartbeat_at ? (
          <time dateTime={worker.last_heartbeat_at} title={formats.exact(worker.last_heartbeat_at)}>
            {formats.relative(worker.last_heartbeat_at, now)}
          </time>
        ) : (
          t("pleiades.fleet.never")
        )}
      </TableCell>
      <TableCell>
        <RowActions worker={worker} fetchedAt={fetchedAt} busy={busy} onPause={onPause} onResume={onResume} />
      </TableCell>
    </TableRow>
  );
}

function ListSkeleton() {
  return (
    <div className="flex flex-col gap-2" data-testid="workers-loading" aria-busy="true">
      {[0, 1, 2, 3, 4].map((index) => (
        <Skeleton key={index} className="h-14" />
      ))}
    </div>
  );
}

interface ListPatch {
  q?: string | null;
  state?: StateFilter | null;
  ownership?: OwnershipFilter | null;
  outdated?: boolean | null;
}

function Filters({ query, onChange }: { query: WorkerListQuery; onChange: (patch: ListPatch) => void }) {
  const { t } = useTranslation();
  return (
    <div role="search" className="flex flex-wrap items-end gap-3">
      <div className="flex flex-col gap-1">
        <label htmlFor="worker-search" className="text-xs font-medium text-muted-foreground">
          {t("pleiades.fleet.search")}
        </label>
        <input id="worker-search" type="search" className={`${FIELD_CLASS} w-72`} placeholder={t("pleiades.fleet.searchPlaceholder")} value={query.search} onChange={(event) => onChange({ q: event.target.value || null })} />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor="worker-state" className="text-xs font-medium text-muted-foreground">
          {t("pleiades.fleet.filterState")}
        </label>
        <select id="worker-state" className={FIELD_CLASS} value={query.state} onChange={(event) => onChange({ state: event.target.value === "all" ? null : (event.target.value as StateFilter) })}>
          {STATE_FILTERS.map((state) => (
            <option key={state} value={state}>
              {t(`pleiades.fleet.stateFilter.${state}`)}
            </option>
          ))}
        </select>
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor="worker-ownership" className="text-xs font-medium text-muted-foreground">
          {t("pleiades.fleet.filterOwnership")}
        </label>
        <select id="worker-ownership" className={FIELD_CLASS} value={query.ownership} onChange={(event) => onChange({ ownership: event.target.value === "all" ? null : (event.target.value as OwnershipFilter) })}>
          {OWNERSHIP_FILTERS.map((ownership) => (
            <option key={ownership} value={ownership}>
              {t(`pleiades.fleet.ownershipFilter.${ownership}`)}
            </option>
          ))}
        </select>
      </div>
      <label className="flex h-9 items-center gap-2 text-sm">
        <input type="checkbox" checked={query.outdatedOnly} onChange={(event) => onChange({ outdated: event.target.checked ? true : null })} />
        {t("pleiades.fleet.outdatedOnly")}
      </label>
    </div>
  );
}

export default function WorkersScreen() {
  const { t } = useTranslation();
  const [params, setParams] = useQueryStates(LIST_PARSERS);
  const cluster = usePleiadesQuery<Cluster>("/pleiades/admin/cluster", { refetchSeconds: 15 });
  const change = usePleiadesChange();
  const now = useNow(30_000);
  const query: WorkerListQuery = {
    search: params.q,
    state: params.state,
    ownership: params.ownership,
    outdatedOnly: params.outdated,
    sort: params.sort,
    order: params.order ?? undefined,
  };
  const onSort = (column: SortKey) => {
    const current = query.order ?? defaultOrder(query.sort);
    if (column === query.sort) void setParams({ order: current === "asc" ? "desc" : "asc" });
    else void setParams({ sort: column === DEFAULT_QUERY.sort ? null : column, order: null });
  };
  const clearFilters = () => void setParams({ q: null, state: null, ownership: null, outdated: null });
  const onPause = (worker: Worker, seconds: number) =>
    change.mutate({ method: "POST", path: workerPausePath(worker.id), body: { duration_seconds: seconds } });
  const onResume = (worker: Worker) => change.mutate({ method: "POST", path: workerResumePath(worker.id) });
  const header = (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <p className="text-sm text-muted-foreground">{t("pleiades.fleet.intro")}</p>
      <AddWorkerButton />
    </div>
  );
  if (cluster.isPending) {
    return (
      <>
        {header}
        <ListSkeleton />
      </>
    );
  }
  if (cluster.isError) {
    return (
      <>
        {header}
        <div className="flex flex-col items-start gap-2">
          <ErrorNote error={cluster.error} />
          <Button variant="outline" size="sm" onClick={() => void cluster.refetch()}>
            {t("pleiades.common.retry")}
          </Button>
        </div>
      </>
    );
  }
  const workers = cluster.data.workers;
  if (workers.length === 0) {
    return (
      <>
        {header}
        <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed p-10 text-center" data-testid="no-workers">
          <Users aria-hidden="true" className="size-8 text-muted-foreground" />
          <h2 className="text-lg font-semibold">{t("pleiades.fleet.empty.title")}</h2>
          <p className="max-w-md text-sm text-muted-foreground">{t("pleiades.fleet.empty.text")}</p>
        </div>
      </>
    );
  }
  const byId = new Map(workers.map((worker) => [worker.id, worker]));
  const rows = selectWorkers(workers.map(toWorkerListRow), query).flatMap((row) => byId.get(row.id) ?? []);
  return (
    <>
      {header}
      <Filters query={query} onChange={(patch) => void setParams(patch)} />
      <GatewayErrorNote error={change.error} />
      {rows.length === 0 ? (
        <div className="flex flex-col items-start gap-2" data-testid="no-match">
          <p className="text-sm text-muted-foreground">{t("pleiades.fleet.noMatch")}</p>
          {hasActiveFilters(query) && (
            <Button variant="outline" size="sm" onClick={clearFilters}>
              {t("pleiades.fleet.clearFilters")}
            </Button>
          )}
        </div>
      ) : (
        <div className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <SortHead column="status" query={query} onSort={onSort}>
                  {t("pleiades.common.state")}
                </SortHead>
                <SortHead column="name" query={query} onSort={onSort}>
                  {t("pleiades.common.name")}
                </SortHead>
                <TableHead>{t("pleiades.fleet.colOwner")}</TableHead>
                <SortHead column="vram" query={query} onSort={onSort}>
                  {t("pleiades.fleet.colGpu")}
                </SortHead>
                <TableHead>{t("pleiades.fleet.colModels")}</TableHead>
                <TableHead>{t("pleiades.fleet.colAgent")}</TableHead>
                <SortHead column="heartbeat" query={query} onSort={onSort}>
                  {t("pleiades.cluster.heartbeat")}
                </SortHead>
                <TableHead>{t("pleiades.common.actions")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((worker) => (
                <WorkerRow key={worker.id} worker={worker} fetchedAt={cluster.dataUpdatedAt} now={now} busy={change.isPending} onPause={onPause} onResume={onResume} />
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </>
  );
}
