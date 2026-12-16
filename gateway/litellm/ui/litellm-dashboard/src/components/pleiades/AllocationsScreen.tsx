"use client";

import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { PleiadesApiError, usePleiadesChange, usePleiadesQuery } from "@/lib/pleiades/api";
import { allocationDraft, type AllocationDraftItem } from "@/lib/pleiades/logic";
import type { AllocationWorker, Allocations, Catalog } from "@/lib/pleiades/types";
import FitStatusBadge from "./FitStatusBadge";
import { ErrorNote, FIELD_CLASS, QueryBoundary, StateBadge, useNumberFormat } from "./PleiadesShared";

function RefusalNote({ error }: { error: PleiadesApiError }) {
  const { t } = useTranslation();
  const number = useNumberFormat();
  const required = error.details.required_gb;
  const available = error.details.available_gb;
  const unknown = Array.isArray(error.details.unknown_models) ? (error.details.unknown_models as string[]) : [];
  return (
    <Alert variant="destructive" role="alert">
      <AlertDescription>
        {t("pleiades.allocations.refused", {
          required: number(typeof required === "number" ? required : null),
          available: number(typeof available === "number" ? available : null),
        })}
        {unknown.length > 0 && ` ${t("pleiades.allocations.unknown", { models: unknown.join(", ") })}`}
      </AlertDescription>
    </Alert>
  );
}

function WorkerAllocation({ worker, catalog, runtimes }: { worker: AllocationWorker; catalog: Catalog; runtimes: string[] }) {
  const { t } = useTranslation();
  const number = useNumberFormat();
  const change = usePleiadesChange();
  const [items, setItems] = useState<AllocationDraftItem[]>(() => allocationDraft(worker, runtimes[0] ?? "ollama"));
  const [model, setModel] = useState("");
  const [runtime, setRuntime] = useState(runtimes[0] ?? "ollama");
  const pending = worker.allocations.filter((a) => a.state === "pending_owner");
  const offered = catalog.models.map((m) => m.model).filter((name) => !items.some((item) => item.model === name));
  const refusal = change.error instanceof PleiadesApiError && change.error.code === "conflict" && change.error.details.reason === "allocation_refused";

  return (
    <div className="flex flex-col gap-3 rounded-md border border-border p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="font-medium">{worker.name}</h3>
          <p className="text-xs text-muted-foreground">
            {t("pleiades.allocations.vram", { free: number(worker.vram_free_gb), total: number(worker.vram_total_gb) })}
            {worker.owner_email && ` · ${t("pleiades.allocations.owner", { owner: worker.owner_email })}`}
          </p>
        </div>
        <StateBadge group="workerState" state={worker.state} />
      </div>
      {pending.length > 0 && <p className="text-sm">{t("pleiades.allocations.waitingOwner", { count: pending.length })}</p>}
      {items.length === 0 && <p className="text-sm text-muted-foreground">{t("pleiades.allocations.none")}</p>}
      <ul className="flex flex-col gap-2">
        {items.map((item) => (
          <li key={item.model} className="flex items-center gap-2 text-sm">
            <span className="flex-1">{item.model}</span>
            <select
              aria-label={t("pleiades.allocations.runtimeOf", { model: item.model })}
              className={`${FIELD_CLASS} w-32`}
              value={item.runtime}
              onChange={(event) =>
                setItems((current) => current.map((i) => (i.model === item.model ? { ...i, runtime: event.target.value } : i)))
              }
            >
              {runtimes.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
            <Button
              size="sm"
              variant="outline"
              aria-label={t("pleiades.allocations.removeModel", { model: item.model, worker: worker.name })}
              onClick={() => setItems((current) => current.filter((i) => i.model !== item.model))}
            >
              {t("pleiades.common.remove")}
            </Button>
          </li>
        ))}
      </ul>
      {worker.announced.length > 0 && (
        <div className="flex flex-col gap-1">
          <h4 className="text-sm font-medium">{t("pleiades.allocations.fitTitle")}</h4>
          <ul className="flex flex-col gap-1">
            {worker.announced.map((m) => (
              <li key={`${m.model}/${m.runtime}`} className="flex flex-wrap items-center gap-2 text-sm">
                <span className="flex-1">{m.model}</span>
                <FitStatusBadge status={m.fit_status} reason={m.fit_reason} />
                <span className="text-xs text-muted-foreground">
                  {t("pleiades.allocations.fitVram", { required: number(m.required_vram_gb), usable: number(m.usable_vram_gb) })}
                  {m.gpu_residency !== null && ` · ${t("pleiades.allocations.residency", { percent: number(m.gpu_residency * 100, 0) })}`}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex flex-wrap items-end gap-2">
        <select
          aria-label={t("pleiades.allocations.modelToAdd", { worker: worker.name })}
          className={`${FIELD_CLASS} w-56`}
          value={model}
          onChange={(event) => setModel(event.target.value)}
        >
          <option value="">-</option>
          {offered.map((name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
        </select>
        <select
          aria-label={t("pleiades.allocations.runtimeToAdd", { worker: worker.name })}
          className={`${FIELD_CLASS} w-32`}
          value={runtime}
          onChange={(event) => setRuntime(event.target.value)}
        >
          {runtimes.map((r) => (
            <option key={r} value={r}>
              {r}
            </option>
          ))}
        </select>
        <Button
          variant="outline"
          disabled={!model}
          aria-label={t("pleiades.allocations.addModel", { worker: worker.name })}
          onClick={() => {
            setItems((current) => [...current, { model, runtime }]);
            setModel("");
          }}
        >
          {t("pleiades.common.add")}
        </Button>
        <Button
          disabled={change.isPending}
          aria-label={t("pleiades.allocations.save", { worker: worker.name })}
          onClick={() =>
            change.mutate({ method: "PUT", path: `/pleiades/admin/workers/${encodeURIComponent(worker.worker_id)}/allocation`, body: { models: items } })
          }
        >
          {t("pleiades.common.save")}
        </Button>
      </div>
      {change.isSuccess && <p className="text-sm text-muted-foreground">{t("pleiades.common.saved")}</p>}
      {refusal && change.error instanceof PleiadesApiError ? <RefusalNote error={change.error} /> : <ErrorNote error={change.error} />}
    </div>
  );
}

export default function AllocationsScreen() {
  const { t } = useTranslation();
  const allocations = usePleiadesQuery<Allocations>("/pleiades/admin/allocations");
  const catalog = usePleiadesQuery<Catalog>("/pleiades/admin/models");
  return (
    <QueryBoundary query={allocations}>
      {(data) => (
        <QueryBoundary query={catalog}>
          {(models) =>
            data.workers.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t("pleiades.cluster.noWorkers")}</p>
            ) : (
              <div className="flex flex-col gap-4">
                {data.workers.map((worker) => (
                  <WorkerAllocation
                    key={`${worker.worker_id}/${worker.allocations.map((a) => `${a.model}:${a.state}`).join(",")}`}
                    worker={worker}
                    catalog={models}
                    runtimes={data.runtimes}
                  />
                ))}
              </div>
            )
          }
        </QueryBoundary>
      )}
    </QueryBoundary>
  );
}
