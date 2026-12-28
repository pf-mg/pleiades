"use client";
import { Download } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { usePleiadesChange } from "@/lib/pleiades/api";
import type { ActivePush } from "@/lib/pleiades/types";
import { bytesPercent, cancelPushPath, bytesToGigabytes } from "@/lib/pleiades/workerDetailLogic";
import { usePanelFormats } from "./usePanelFormats";
import WorkerErrorNote from "./WorkerErrorNote";

export default function PushBanner({ workerId, push }: { workerId: string; push: ActivePush | null }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const cancel = usePleiadesChange();
  if (!push) return null;
  const percent = bytesPercent(push.bytes_done, push.bytes_total) ?? push.percent ?? 0;
  const figures = push.bytes_total
    ? t("pleiades.detail.push.bytes", { done: formats.gigabytes(bytesToGigabytes(push.bytes_done ?? 0)), total: formats.gigabytes(bytesToGigabytes(push.bytes_total)) })
    : null;
  return (
    <div className="flex flex-col gap-2 rounded-md border border-border p-3" data-testid="active-push">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1 text-sm font-medium">
          <Download aria-hidden="true" className="size-4" />
          {t(push.state === "interrupted" ? "pleiades.detail.push.reconnecting" : "pleiades.detail.push.downloading", { model: push.model })}
        </span>
        <Button size="sm" variant="outline" disabled={cancel.isPending} onClick={() => cancel.mutate({ method: "POST", path: cancelPushPath(workerId, push.operation_id) })}>
          {t("pleiades.detail.push.cancel")}
        </Button>
      </div>
      <div role="progressbar" aria-label={t("pleiades.fleet.pushLabel", { model: push.model })} aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100} className="h-2 rounded bg-muted">
        <div className="h-full rounded bg-chart-1" style={{ width: `${percent}%` }} />
      </div>
      <span className="flex gap-2 text-xs text-muted-foreground">
        <span>{t("pleiades.detail.push.percent", { percent: formats.number(percent, 0) })}</span>
        {figures && <span>{figures}</span>}
      </span>
      <WorkerErrorNote error={cancel.error} />
    </div>
  );
}
