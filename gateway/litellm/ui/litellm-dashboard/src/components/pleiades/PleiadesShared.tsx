"use client";

import type { UseQueryResult } from "@tanstack/react-query";
import type { ParseKeys } from "i18next";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import useAuthorized from "@/app/(dashboard)/hooks/useAuthorized";
import LoadingScreen from "@/components/common_components/LoadingScreen";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { PleiadesApiError } from "@/lib/pleiades/api";

export const FIELD_CLASS =
  "h-9 w-full min-w-0 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-xs outline-none focus-visible:ring-3 focus-visible:ring-ring/50 dark:bg-input/30";

export function PleiadesScreen({
  title,
  description,
  children,
}: {
  title: ParseKeys;
  description: ParseKeys;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  const { isLoading, isAuthorized } = useAuthorized();
  if (isLoading || !isAuthorized) return <LoadingScreen />;
  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-6 p-6">
      <div>
        <h1 className="text-2xl font-semibold text-foreground">{t(title)}</h1>
        <p className="mt-1 text-sm text-muted-foreground">{t(description)}</p>
      </div>
      {children}
    </div>
  );
}

export function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3">
      <h2 id={id} className="text-lg font-semibold text-foreground">
        {title}
      </h2>
      {children}
    </section>
  );
}

export function ErrorNote({ error }: { error: Error | null }) {
  const { t } = useTranslation();
  if (!error) return null;
  const forbidden = error instanceof PleiadesApiError && error.status === 403;
  return (
    <Alert variant="destructive" role="alert">
      <AlertDescription>{forbidden ? t("pleiades.common.forbidden") : error.message || t("pleiades.common.error")}</AlertDescription>
    </Alert>
  );
}

export function QueryBoundary<T>({
  query,
  children,
}: {
  query: UseQueryResult<T, Error>;
  children: (data: T) => ReactNode;
}) {
  const { t } = useTranslation();
  if (query.isPending) return <p className="text-sm text-muted-foreground">{t("pleiades.common.loading")}</p>;
  if (query.isError) {
    return (
      <div className="flex flex-col items-start gap-2">
        <ErrorNote error={query.error} />
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
          {t("pleiades.common.retry")}
        </Button>
      </div>
    );
  }
  return <>{children(query.data)}</>;
}

const STATE_VARIANT: Record<string, "default" | "secondary" | "destructive" | "outline"> = {
  online: "default",
  available: "default",
  done: "default",
  active: "default",
  offline: "secondary",
  paused: "secondary",
  queued: "secondary",
  pending_approval: "outline",
  pending_owner: "outline",
  local_only: "outline",
  leased: "outline",
  running: "outline",
  unavailable: "destructive",
  blocked: "destructive",
  failed: "destructive",
  max_retries_exceeded: "destructive",
};

export function StateBadge({ group, state }: { group: "workerState" | "modelState" | "jobState" | "allocationState"; state: string }) {
  const { t } = useTranslation();
  return <Badge variant={STATE_VARIANT[state] ?? "secondary"}>{t(`pleiades.${group}.${state}` as ParseKeys, { defaultValue: state })}</Badge>;
}

export function useNumberFormat(maximumFractionDigits = 1) {
  const { i18n } = useTranslation();
  return (value: number | null | undefined, digits: number = maximumFractionDigits): string =>
    value === null || value === undefined ? "-" : new Intl.NumberFormat(i18n.language, { maximumFractionDigits: digits }).format(value);
}

export function useDateFormat() {
  const { i18n } = useTranslation();
  return (value: string | null | undefined): string =>
    value ? new Intl.DateTimeFormat(i18n.language, { dateStyle: "short", timeStyle: "medium" }).format(new Date(value)) : "-";
}

export function Field({ label, htmlFor, children }: { label: string; htmlFor: string; children: ReactNode }) {
  return (
    <div className="flex min-w-40 flex-1 flex-col gap-1">
      <label htmlFor={htmlFor} className="text-xs font-medium text-muted-foreground">
        {label}
      </label>
      {children}
    </div>
  );
}
