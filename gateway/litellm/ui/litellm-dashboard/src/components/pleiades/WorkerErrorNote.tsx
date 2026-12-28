"use client";
import type { ParseKeys } from "i18next";
import { CircleAlert } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { PleiadesApiError } from "@/lib/pleiades/api";
import { usePanelFormats } from "./usePanelFormats";
import { workerErrorMessage } from "./workerErrorMessage";

export function Notice({ children, tone = "error" }: { children: ReactNode; tone?: "error" | "info" }) {
  return (
    <Alert role="alert" className={tone === "error" ? "border-destructive" : undefined}>
      <CircleAlert aria-hidden="true" />
      <AlertDescription className="flex flex-col gap-1">{children}</AlertDescription>
    </Alert>
  );
}

export function CodeNote({ code, details, tone = "error" }: { code: string; details: Record<string, unknown>; tone?: "error" | "info" }) {
  const { t, i18n } = useTranslation();
  const formats = usePanelFormats();
  const view = workerErrorMessage(code, details, (key) => i18n.exists(key), formats);
  return (
    <Notice tone={tone}>
      <span>{t(view.key as ParseKeys, view.values)}</span>
      <span className="text-xs text-muted-foreground">{t("pleiades.errors.codeDetail", { code: view.code })}</span>
    </Notice>
  );
}

export default function WorkerErrorNote({ error }: { error: Error | null | undefined }) {
  if (!error) return null;
  if (error instanceof PleiadesApiError) return <CodeNote code={error.code} details={error.details} />;
  return <CodeNote code="unknown" details={{}} />;
}

export function ResultText({ code, model }: { code: string | null; model: string }) {
  const { t, i18n } = useTranslation();
  const formats = usePanelFormats();
  if (!code) return <>-</>;
  const view = workerErrorMessage(code, { model }, (key) => i18n.exists(key), formats);
  return <>{view.known ? t(view.key as ParseKeys, view.values) : code}</>;
}
