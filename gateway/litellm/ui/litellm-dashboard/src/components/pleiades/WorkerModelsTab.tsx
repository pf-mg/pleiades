"use client";
import { Trash2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { PleiadesApiError, usePleiadesChange } from "@/lib/pleiades/api";
import type { ParseKeys } from "i18next";
import type { DetailModel, WorkerDetail } from "@/lib/pleiades/types";
import { allocationChanged, allocationPath, AUTO_RUNTIME, initialAllocation, removeModelPath, setRuntime, toggleAllocation, type AllocationDraftEntry } from "@/lib/pleiades/workerDetailLogic";
import FitStatusBadge from "./FitStatusBadge";
import { FIELD_CLASS } from "./PleiadesShared";
import { usePanelFormats } from "./usePanelFormats";
import PushBanner from "./PushBanner";
import WorkerErrorNote, { Notice } from "./WorkerErrorNote";

interface Refusal {
  code?: string;
  model?: string;
  state?: string;
  reason?: string;
}

function AllocationRefusal({ error }: { error: PleiadesApiError }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const refusals = Array.isArray(error.details.refusals) ? (error.details.refusals as Refusal[]) : [];
  if (error.code === "conflict" && error.details.reason === "model_not_allowed") {
    return (
      <Notice>
          <ul className="flex flex-col gap-1">
            {refusals.map((refusal) => (
              <li key={refusal.model}>
                {t("pleiades.detail.allocation.notAllowed", {
                  model: refusal.model ?? "-",
                  state: t(`pleiades.modelState.${refusal.state ?? "unavailable"}` as ParseKeys, { defaultValue: refusal.state ?? "-" }),
                })}
              </li>
            ))}
          </ul>
      </Notice>
    );
  }
  if (error.code === "conflict" && error.details.reason === "allocation_refused") {
    const unknown = Array.isArray(error.details.unknown_models) ? (error.details.unknown_models as string[]) : [];
    const required = error.details.required_gb;
    const available = error.details.available_gb;
    return (
      <Notice>
          {t("pleiades.allocations.refused", {
            required: typeof required === "number" ? formats.number(required) : "-",
            available: typeof available === "number" ? formats.number(available) : "-",
          })}
          {unknown.length > 0 && ` ${t("pleiades.allocations.unknown", { models: unknown.join(", ") })}`}
      </Notice>
    );
  }
  return <WorkerErrorNote error={error} />;
}

function RemoveDialog({ workerId, workerName, model, onClose }: { workerId: string; workerName: string; model: string | null; onClose: () => void }) {
  const { t } = useTranslation();
  const change = usePleiadesChange();
  return (
    <AlertDialog open={model !== null} onOpenChange={(open) => !open && onClose()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{t("pleiades.detail.remove.title", { model: model ?? "" })}</AlertDialogTitle>
          <AlertDialogDescription>{t("pleiades.detail.remove.text", { model: model ?? "", worker: workerName })}</AlertDialogDescription>
        </AlertDialogHeader>
        <WorkerErrorNote error={change.error} />
        <AlertDialogFooter>
          <AlertDialogCancel>{t("pleiades.common.cancel")}</AlertDialogCancel>
          <Button
            disabled={change.isPending}
            onClick={() => {
              if (model === null) return;
              change.mutate({ method: "DELETE", path: removeModelPath(workerId, model) }, { onSuccess: onClose });
            }}
          >
            {t("pleiades.detail.remove.confirm")}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

function ModelRow({ row, workerName, draft, runtimes, onToggle, onRuntime, onRemove }: { row: DetailModel; workerName: string; draft: AllocationDraftEntry | undefined; runtimes: string[]; onToggle: (on: boolean) => void; onRuntime: (runtime: string) => void; onRemove: () => void }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  return (
    <TableRow data-testid="model-row">
      <TableCell className="font-medium">{row.model}</TableCell>
      <TableCell>{row.size_bytes === null ? "-" : formats.gigabytes(row.size_bytes / 1024 ** 3)}</TableCell>
      <TableCell>{row.fit_status ? <FitStatusBadge status={row.fit_status} reason={row.fit_reason} /> : <span className="text-xs text-muted-foreground">{t("pleiades.detail.models.notAnnounced")}</span>}</TableCell>
      <TableCell className="text-xs">
        {row.required_vram_gb === null ? "-" : t("pleiades.allocations.fitVram", { required: formats.number(row.required_vram_gb), usable: formats.number(row.usable_vram_gb) })}
      </TableCell>
      <TableCell className="text-xs">{row.gpu_residency === null ? "-" : t("pleiades.allocations.residency", { percent: formats.number(row.gpu_residency * 100, 0) })}</TableCell>
      <TableCell>
        <div className="flex items-center gap-2">
          <Switch checked={draft !== undefined} onCheckedChange={onToggle} aria-label={t("pleiades.detail.models.allocatedSwitch", { model: row.model })} />
          <span className="text-xs">{draft !== undefined ? t("pleiades.detail.models.allocated") : t("pleiades.detail.models.notAllocated")}</span>
          {draft !== undefined && (
            <select aria-label={t("pleiades.allocations.runtimeOf", { model: row.model })} className={`${FIELD_CLASS} w-40`} value={draft.runtime} onChange={(event) => onRuntime(event.target.value)}>
              <option value={AUTO_RUNTIME}>{t("pleiades.allocations.runtimeAuto")}</option>
              {runtimes.map((runtime) => (
                <option key={runtime} value={runtime}>
                  {runtime}
                </option>
              ))}
            </select>
          )}
        </div>
      </TableCell>
      <TableCell>
        {row.installed && (
          <Button size="icon-sm" variant="ghost" aria-label={t("pleiades.allocations.removeModel", { model: row.model, worker: workerName })} onClick={onRemove}>
            <Trash2 aria-hidden="true" />
          </Button>
        )}
      </TableCell>
    </TableRow>
  );
}

function ModelsTable({ workerId, data, runtimes }: { workerId: string; data: WorkerDetail; runtimes: string[] }) {
  const { t } = useTranslation();
  const change = usePleiadesChange();
  const saved = initialAllocation(data.models, data.allocation_runtimes);
  const [draft, setDraft] = useState<AllocationDraftEntry[]>(saved);
  const [removing, setRemoving] = useState<string | null>(null);
  const dirty = allocationChanged(draft, saved);
  return (
    <>
      {data.models.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t("pleiades.detail.models.empty")}</p>
      ) : (
        <div className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{t("pleiades.common.model")}</TableHead>
                <TableHead>{t("pleiades.detail.models.size")}</TableHead>
                <TableHead>{t("pleiades.detail.models.fit")}</TableHead>
                <TableHead>{t("pleiades.detail.models.vram")}</TableHead>
                <TableHead>{t("pleiades.detail.models.residency")}</TableHead>
                <TableHead>{t("pleiades.detail.models.allocation")}</TableHead>
                <TableHead>{t("pleiades.common.actions")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.models.map((row) => (
                <ModelRow
                  key={row.model}
                  row={row}
                  workerName={data.worker.name}
                  draft={draft.find((entry) => entry.model === row.model)}
                  runtimes={runtimes}
                  onToggle={(on) => setDraft((current) => toggleAllocation(current, row.model, on, AUTO_RUNTIME))}
                  onRuntime={(runtime) => setDraft((current) => setRuntime(current, row.model, runtime))}
                  onRemove={() => setRemoving(row.model)}
                />
              ))}
            </TableBody>
          </Table>
        </div>
      )}
      {!data.installed_known && <p className="text-xs text-muted-foreground">{t("pleiades.detail.models.inventoryUnknown")}</p>}
      <div className="flex flex-wrap items-center gap-3">
        <Button disabled={!dirty || change.isPending} onClick={() => change.mutate({ method: "PUT", path: allocationPath(workerId), body: { models: draft } })}>
          {t("pleiades.detail.models.saveAllocation")}
        </Button>
        {change.isSuccess && !dirty && <span className="text-sm text-muted-foreground">{t("pleiades.common.saved")}</span>}
      </div>
      {change.error instanceof PleiadesApiError ? <AllocationRefusal error={change.error} /> : null}
      <RemoveDialog workerId={workerId} workerName={data.worker.name} model={removing} onClose={() => setRemoving(null)} />
    </>
  );
}

export default function WorkerModelsTab({ workerId, data, runtimes, showPush }: { workerId: string; data: WorkerDetail; runtimes: string[]; showPush: boolean }) {
  const { t } = useTranslation();
  const signature = data.models.map((row) => `${row.model}:${row.allocated}:${row.runtime ?? ""}`).join("|");
  return (
    <div className="flex flex-col gap-4">
      {showPush && <PushBanner workerId={workerId} push={data.active_push} />}
      {data.pending_allocations.length > 0 && <p className="text-sm">{t("pleiades.allocations.waitingOwner", { count: data.pending_allocations.length })}</p>}
      <ModelsTable key={signature} workerId={workerId} data={data} runtimes={runtimes} />
    </div>
  );
}

