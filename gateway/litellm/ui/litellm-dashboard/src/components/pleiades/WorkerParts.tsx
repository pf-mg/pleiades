"use client";
import { CircleAlert, Download, PauseCircle, RefreshCw, RotateCcw, TriangleAlert } from "lucide-react";
import type { ParseKeys } from "i18next";
import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/badge";
import { chipSplit, pauseRemaining, ratioPercent } from "@/lib/pleiades/logic";
import type { ActivePush, PauseInfo, UpdateState, Worker } from "@/lib/pleiades/types";
import { useNow } from "./useNow";
import { usePanelFormats } from "./usePanelFormats";

const DOT_TOKEN: Record<string, string> = {
  online: "bg-chart-3",
  paused: "bg-chart-1",
  offline: "bg-muted-foreground",
  revoked: "bg-destructive",
};

export function StateDot({ state }: { state: string }) {
  const { t } = useTranslation();
  return (
    <span className="inline-flex items-center gap-2 text-sm">
      <span aria-hidden="true" data-testid="state-dot" className={`size-2.5 rounded-full ${DOT_TOKEN[state] ?? "bg-muted-foreground"}`} />
      {t(`pleiades.workerState.${state}` as ParseKeys, { defaultValue: state })}
    </span>
  );
}

export function PauseIndicator({ pause, fetchedAt }: { pause: PauseInfo; fetchedAt: number }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const now = useNow(1000);
  const remaining = pauseRemaining(pause.remaining_seconds, fetchedAt, Math.max(now, fetchedAt));
  const label = pause.paused_by === "admin" ? t("pleiades.pause.byAdmin") : t("pleiades.pause.byOwner");
  return (
    <span className="inline-flex flex-wrap items-center gap-1 text-xs text-muted-foreground" data-testid="pause-indicator">
      <PauseCircle aria-hidden="true" className="size-3.5" />
      <span>{label}</span>
      <span>{t("pleiades.pause.remaining", { time: formats.duration(remaining) })}</span>
    </span>
  );
}

export function OwnerBadge({ worker }: { worker: Pick<Worker, "owner_user_id" | "owner_email"> }) {
  const { t } = useTranslation();
  if (!worker.owner_user_id) return <Badge variant="secondary">{t("pleiades.fleet.clusterBadge")}</Badge>;
  return <Badge variant="outline">{worker.owner_email ?? t("pleiades.fleet.ownerUnknown")}</Badge>;
}

const UPDATE_ICON: Partial<Record<UpdateState, typeof RefreshCw>> = {
  outdated: TriangleAlert,
  updating: RefreshCw,
  failed: CircleAlert,
  rolled_back: RotateCcw,
};

export function VersionBadge({ worker }: { worker: Pick<Worker, "agent_version" | "update_state"> }) {
  const { t } = useTranslation();
  const Icon = UPDATE_ICON[worker.update_state];
  return (
    <div className="flex flex-col items-start gap-1">
      <Badge variant="outline">{worker.agent_version ?? t("pleiades.fleet.noVersion")}</Badge>
      {Icon && (
        <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
          <Icon aria-hidden="true" className="size-3.5" />
          {t(`pleiades.updateState.${worker.update_state}` as ParseKeys)}
        </span>
      )}
    </div>
  );
}

export function VramBar({ used, total, label }: { used: number; total: number; label: string }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  if (total <= 0) return <span className="text-xs text-muted-foreground">{t("pleiades.fleet.noVram")}</span>;
  const percent = ratioPercent(used, total);
  return (
    <div className="flex flex-col gap-1">
      <span className="text-xs">{t("pleiades.fleet.vramUsed", { used: formats.gigabytes(used), total: formats.gigabytes(total) })}</span>
      <div role="progressbar" aria-label={label} aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100} className="h-1.5 w-28 rounded bg-muted">
        <div className="h-full rounded bg-chart-2" style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}

export function ModelChips({ models, visible = 2 }: { models: readonly string[]; visible?: number }) {
  const { t } = useTranslation();
  const { shown, rest } = chipSplit(models, visible);
  if (models.length === 0) return <span className="text-xs text-muted-foreground">{t("pleiades.cluster.noModels")}</span>;
  return (
    <div className="flex flex-wrap gap-1">
      {shown.map((model) => (
        <span key={model} className="rounded border border-border px-1.5 py-0.5 text-xs">
          {model}
        </span>
      ))}
      {rest > 0 && <span className="rounded border border-dashed border-border px-1.5 py-0.5 text-xs text-muted-foreground">{t("pleiades.fleet.moreModels", { count: rest })}</span>}
    </div>
  );
}

export function PushProgress({ push }: { push: ActivePush }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const percent = push.percent ?? 0;
  const text = push.percent === null ? t("pleiades.fleet.pushStarting", { model: push.model }) : t("pleiades.fleet.pushProgress", { model: push.model, percent: formats.number(push.percent, 0) });
  return (
    <div className="flex flex-col gap-1" data-testid="push-progress">
      <span className="inline-flex items-center gap-1 text-xs">
        <Download aria-hidden="true" className="size-3.5" />
        {text}
      </span>
      <div role="progressbar" aria-label={t("pleiades.fleet.pushLabel", { model: push.model })} aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100} className="h-1.5 w-28 rounded bg-muted">
        <div className="h-full rounded bg-chart-1" style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}
