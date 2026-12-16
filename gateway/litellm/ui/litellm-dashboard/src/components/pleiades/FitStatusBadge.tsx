"use client";

import type { ParseKeys } from "i18next";
import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/badge";

const FIT_VARIANT: Record<string, "default" | "secondary" | "destructive" | "outline"> = {
  fits: "default",
  too_large: "destructive",
  offloaded: "destructive",
  unknown_vram: "outline",
};

export default function FitStatusBadge({ status, reason }: { status: string | null; reason?: string | null }) {
  const { t } = useTranslation();
  const key = status ?? "unknown_vram";
  return (
    <Badge variant={FIT_VARIANT[key] ?? "secondary"} title={reason || undefined}>
      {t(`pleiades.fitStatus.${key}` as ParseKeys, { defaultValue: key })}
    </Badge>
  );
}
