"use client";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { usePleiadesChange } from "@/lib/pleiades/api";
import { PAUSE_DURATIONS, pauseRemaining, workerPausePath, workerResumePath } from "@/lib/pleiades/logic";
import type { DetailWorker, PauseInfo, WorkerDetail } from "@/lib/pleiades/types";
import { removeWorkerPath, typedNameMatches } from "@/lib/pleiades/workerDetailLogic";
import { FIELD_CLASS, Section } from "./PleiadesShared";
import { useNow } from "./useNow";
import { usePanelFormats } from "./usePanelFormats";
import WorkerErrorNote from "./WorkerErrorNote";
import WorkerSafetySection from "./WorkerSafetySection";
import { WorkerScheduleSection, WorkerScopeSection } from "./WorkerScopeSection";
import WorkerTokenSection from "./WorkerTokenSection";
import { PauseIndicator } from "./PauseIndicator";

function UseScope({ worker }: { worker: DetailWorker }) {
  const { t } = useTranslation();
  if (!worker.owner_user_id || !worker.use_scope) return <Badge variant="secondary">{t("pleiades.fleet.clusterBadge")}</Badge>;
  return (
    <div className="flex flex-col gap-1">
      <p className="text-sm" data-testid="use-scope">
        {t("pleiades.detail.settings.useScope", { scope: t(`pleiades.useScope.${worker.use_scope}`) })}
      </p>
      <p className="text-xs text-muted-foreground">{t("pleiades.workerAdmin.useScopeNote")}</p>
    </div>
  );
}

function PauseFacts({ pause }: { pause: PauseInfo }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const rows: [string, string][] = [
    [t("pleiades.detail.settings.pauseOrigin"), pause.paused_by === "admin" ? t("pleiades.pause.byAdmin") : t("pleiades.pause.byOwner")],
    [t("pleiades.detail.settings.pauseStarted"), pause.started_at ? formats.exact(pause.started_at) : "-"],
    [t("pleiades.detail.settings.pauseDuration"), pause.duration_seconds === null ? "-" : formats.duration(pause.duration_seconds)],
    [t("pleiades.detail.settings.pauseDeadline"), formats.exact(pause.paused_until)],
  ];
  return (
    <dl className="grid grid-cols-1 gap-3 md:grid-cols-2" data-testid="pause-facts">
      {rows.map(([label, value]) => (
        <div key={label} className="flex flex-col gap-0.5">
          <dt className="text-xs text-muted-foreground">{label}</dt>
          <dd className="text-sm">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function PauseControls({ worker, fetchedAt }: { worker: DetailWorker; fetchedAt: number }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const now = useNow(1000);
  const change = usePleiadesChange();
  const [seconds, setSeconds] = useState<number>(PAUSE_DURATIONS[0]);
  const [confirming, setConfirming] = useState(false);
  const pause = worker.pause;
  const remaining = pause ? pauseRemaining(pause.remaining_seconds, fetchedAt, Math.max(now, fetchedAt)) : 0;
  if (worker.state === "revoked") return null;
  return (
    <div className="flex flex-col gap-3">
      {pause ? (
        <>
          <PauseIndicator pause={pause} fetchedAt={fetchedAt} />
          <PauseFacts pause={pause} />
          <div>
            <Button variant="outline" disabled={change.isPending} onClick={() => setConfirming(true)}>
              {t("pleiades.fleet.actions.endPause")}
            </Button>
          </div>
          <AlertDialog open={confirming} onOpenChange={setConfirming}>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>{t("pleiades.fleet.endPause.title", { worker: worker.name })}</AlertDialogTitle>
                <AlertDialogDescription>{t("pleiades.fleet.endPause.text", { worker: worker.name, time: formats.duration(remaining) })}</AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>{t("pleiades.common.cancel")}</AlertDialogCancel>
                <AlertDialogAction onClick={() => change.mutate({ method: "POST", path: workerResumePath(worker.id) })}>{t("pleiades.fleet.endPause.confirm")}</AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </>
      ) : (
        <form
          aria-label={t("pleiades.detail.settings.pauseForm")}
          className="flex flex-wrap items-end gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            change.mutate({ method: "POST", path: workerPausePath(worker.id), body: { duration_seconds: seconds } });
          }}
        >
          <div className="flex flex-col gap-1">
            <label htmlFor="pause-duration" className="text-xs font-medium text-muted-foreground">
              {t("pleiades.detail.settings.pauseFor")}
            </label>
            <select id="pause-duration" className={`${FIELD_CLASS} w-40`} value={seconds} onChange={(event) => setSeconds(Number(event.target.value))}>
              {PAUSE_DURATIONS.map((value) => (
                <option key={value} value={value}>
                  {formats.duration(value)}
                </option>
              ))}
            </select>
          </div>
          <Button type="submit" disabled={change.isPending}>
            {t("pleiades.fleet.actions.pause")}
          </Button>
        </form>
      )}
      <WorkerErrorNote error={change.error} />
    </div>
  );
}

function RemoveWorker({ worker, onRemoved }: { worker: DetailWorker; onRemoved: () => void }) {
  const { t } = useTranslation();
  const change = usePleiadesChange();
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  if (worker.state === "revoked") return <p className="text-sm text-muted-foreground">{t("pleiades.errors.worker_revoked")}</p>;
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-muted-foreground">{t("pleiades.detail.settings.removeText")}</p>
      <div>
        <Button variant="outline" className="border-destructive" onClick={() => setOpen(true)}>
          {t("pleiades.detail.settings.remove")}
        </Button>
      </div>
      <AlertDialog
        open={open}
        onOpenChange={(next) => {
          setOpen(next);
          if (!next) setTyped("");
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t("pleiades.detail.settings.removeTitle", { worker: worker.name })}</AlertDialogTitle>
            <AlertDialogDescription>{t("pleiades.detail.settings.removeConfirmText", { worker: worker.name })}</AlertDialogDescription>
          </AlertDialogHeader>
          <input aria-label={t("pleiades.detail.settings.typeName")} className={FIELD_CLASS} value={typed} autoComplete="off" onChange={(event) => setTyped(event.target.value)} />
          <WorkerErrorNote error={change.error} />
          <AlertDialogFooter>
            <AlertDialogCancel>{t("pleiades.common.cancel")}</AlertDialogCancel>
            <Button
              disabled={!typedNameMatches(typed, worker.name) || change.isPending}
              onClick={() => change.mutate({ method: "DELETE", path: removeWorkerPath(worker.id) }, { onSuccess: onRemoved })}
            >
              {t("pleiades.detail.settings.removeConfirm")}
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

function Facts({ worker }: { worker: DetailWorker }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const gpus = worker.hardware.gpus ?? [];
  const security = Object.entries(worker.security).filter(([, value]) => ["string", "number", "boolean"].includes(typeof value));
  const rows: [string, string][] = [
    [t("pleiades.detail.settings.workerId"), worker.id],
    [t("pleiades.common.created"), formats.exact(worker.created_at)],
    [t("pleiades.detail.settings.mode"), worker.mode ?? "-"],
    [t("pleiades.detail.settings.cpuThreads"), worker.hardware.cpu_threads === undefined ? "-" : formats.number(worker.hardware.cpu_threads, 0)],
    [t("pleiades.detail.settings.ram"), worker.hardware.ram_total_gb === undefined ? "-" : formats.gigabytes(worker.hardware.ram_total_gb)],
    ...gpus.map((gpu, index): [string, string] => [
      t("pleiades.detail.settings.gpuN", { index: index + 1, name: gpu.name }),
      t("pleiades.detail.settings.gpuVram", { total: formats.gigabytes(gpu.vram_total_gb), free: formats.gigabytes(gpu.vram_free_gb) }),
    ]),
  ];
  return (
    <>
      <dl className="grid grid-cols-1 gap-3 md:grid-cols-2">
        {rows.map(([label, value]) => (
          <div key={label} className="flex flex-col gap-0.5">
            <dt className="text-xs text-muted-foreground">{label}</dt>
            <dd className="text-sm break-all">{value}</dd>
          </div>
        ))}
      </dl>
      <h4 className="text-sm font-medium">{t("pleiades.detail.settings.security")}</h4>
      {security.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t("pleiades.detail.settings.securityNone")}</p>
      ) : (
        <dl className="grid grid-cols-1 gap-2 md:grid-cols-2">
          {security.map(([key, value]) => (
            <div key={key} className="flex gap-2 text-sm">
              <dt className="text-muted-foreground">{key}</dt>
              <dd>{String(value)}</dd>
            </div>
          ))}
        </dl>
      )}
    </>
  );
}

export default function WorkerSettingsTab({ data, fetchedAt, onRemoved }: { data: WorkerDetail; fetchedAt: number; onRemoved: () => void }) {
  const { t } = useTranslation();
  const worker = data.worker;
  const revoked = worker.state === "revoked";
  return (
    <div className="flex flex-col gap-6">
      <Section id="settings-scope" title={t("pleiades.detail.settings.scopeTitle")}>
        <UseScope worker={worker} />
      </Section>
      <Section id="settings-safety" title={t("pleiades.workerAdmin.safety.title")}>
        <WorkerSafetySection worker={worker} />
      </Section>
      {!revoked && (
        <>
          <Section id="settings-model-scope" title={t("pleiades.workerAdmin.scope.title")}>
            <WorkerScopeSection workerId={worker.id} knownModels={data.models.map((row) => row.model)} />
          </Section>
          <Section id="settings-schedule" title={t("pleiades.workerAdmin.schedule.title")}>
            <WorkerScheduleSection workerId={worker.id} />
          </Section>
          <Section id="settings-token" title={t("pleiades.workerAdmin.token.title")}>
            <WorkerTokenSection worker={worker} />
          </Section>
        </>
      )}
      <Section id="settings-pause" title={t("pleiades.detail.settings.pauseTitle")}>
        <PauseControls worker={worker} fetchedAt={fetchedAt} />
      </Section>
      <Section id="settings-facts" title={t("pleiades.detail.settings.factsTitle")}>
        <Facts worker={worker} />
      </Section>
      <Section id="settings-remove" title={t("pleiades.detail.settings.removeTitleSection")}>
        <RemoveWorker worker={worker} onRemoved={onRemoved} />
      </Section>
    </div>
  );
}
