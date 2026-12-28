"use client";
import { PauseCircle } from "lucide-react";
import { useTranslation } from "react-i18next";
import { pauseRemaining } from "@/lib/pleiades/logic";
import type { PauseInfo } from "@/lib/pleiades/types";
import { useNow } from "./useNow";
import { usePanelFormats } from "./usePanelFormats";

export function PauseIndicator({ pause, fetchedAt }: { pause: PauseInfo; fetchedAt: number }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const now = useNow(1000);
  const remaining = pauseRemaining(pause.remaining_seconds, fetchedAt, Math.max(now, fetchedAt));
  const label = pause.paused_by === "admin" ? t("pleiades.pause.byAdmin") : t("pleiades.pause.byOwner");
  return (
    <span className="inline-flex flex-wrap items-center gap-1 text-xs text-muted-foreground" data-testid="pause-indicator">
      <PauseCircle aria-hidden="true" className="size-3.5" data-testid="pause-icon" />
      <span>{label}</span>
      <span>{t("pleiades.pause.remaining", { time: formats.duration(remaining) })}</span>
    </span>
  );
}

export default PauseIndicator;
