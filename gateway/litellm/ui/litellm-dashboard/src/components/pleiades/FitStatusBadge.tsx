"use client";
import { CircleAlert, CircleCheck, CircleHelp, TriangleAlert } from "lucide-react";
import type { ParseKeys } from "i18next";
import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/badge";

const FIT_ICON: Record<string, typeof CircleCheck> = {
  fits: CircleCheck,
  too_large: TriangleAlert,
  offloaded: CircleAlert,
  unknown_vram: CircleHelp,
};

const FIT_PROBLEM = new Set(["too_large", "offloaded"]);

export default function FitStatusBadge({ status, reason }: { status: string | null; reason?: string | null }) {
  const { t } = useTranslation();
  const key = status ?? "unknown_vram";
  const Icon = FIT_ICON[key] ?? CircleHelp;
  return (
    <Badge variant="outline" className={FIT_PROBLEM.has(key) ? "border-destructive" : undefined} title={reason || undefined}>
      <Icon aria-hidden="true" />
      {t(`pleiades.fitStatus.${key}` as ParseKeys, { defaultValue: key })}
    </Badge>
  );
}
