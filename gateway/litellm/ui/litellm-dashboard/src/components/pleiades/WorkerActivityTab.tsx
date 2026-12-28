"use client";
import { CircleX } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { parseAsStringLiteral, useQueryState } from "nuqs";
import type { ParseKeys } from "i18next";
import type { ReactNode } from "react";
import type { WorkerDetail } from "@/lib/pleiades/types";
import { usePanelFormats } from "./usePanelFormats";
import { ResultText } from "./WorkerErrorNote";

export const ACTIVITY_SECTIONS = ["jobs", "operations", "updates"] as const;
type Section = (typeof ACTIVITY_SECTIONS)[number];

const FAILED_JOBS = new Set(["failed", "max_retries_exceeded"]);

function StatusBadge({ failed, children }: { failed: boolean; children: ReactNode }) {
  return (
    <Badge variant="outline" className={failed ? "border-destructive" : undefined}>
      {failed && <CircleX aria-hidden="true" />}
      {children}
    </Badge>
  );
}

function Empty({ section }: { section: Section }) {
  const { t } = useTranslation();
  return <p className="text-sm text-muted-foreground">{t(`pleiades.detail.activity.empty.${section}`)}</p>;
}

function Jobs({ data }: { data: WorkerDetail }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  if (data.jobs.length === 0) return <Empty section="jobs" />;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>{t("pleiades.common.model")}</TableHead>
          <TableHead>{t("pleiades.common.state")}</TableHead>
          <TableHead>{t("pleiades.common.created")}</TableHead>
          <TableHead>{t("pleiades.detail.activity.error")}</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {data.jobs.map((job) => (
          <TableRow key={job.id}>
            <TableCell>{job.model}</TableCell>
            <TableCell>
              <StatusBadge failed={FAILED_JOBS.has(job.state)}>{t(`pleiades.jobState.${job.state}` as ParseKeys, { defaultValue: job.state })}</StatusBadge>
            </TableCell>
            <TableCell className="text-xs">{formats.exact(job.created_at)}</TableCell>
            <TableCell className="text-xs">{job.error_code ?? "-"}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function Operations({ data }: { data: WorkerDetail }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  if (data.operations.length === 0) return <Empty section="operations" />;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>{t("pleiades.detail.activity.kind")}</TableHead>
          <TableHead>{t("pleiades.common.model")}</TableHead>
          <TableHead>{t("pleiades.common.state")}</TableHead>
          <TableHead>{t("pleiades.detail.activity.result")}</TableHead>
          <TableHead>{t("pleiades.detail.activity.started")}</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {data.operations.map((operation) => (
          <TableRow key={operation.id}>
            <TableCell>{t(`pleiades.opKind.${operation.kind}`)}</TableCell>
            <TableCell>{operation.model}</TableCell>
            <TableCell>
              <StatusBadge failed={operation.state === "failed" || operation.state === "preflight_refused"}>{t(`pleiades.opState.${operation.state}`, { model: operation.model })}</StatusBadge>
            </TableCell>
            <TableCell className="text-xs">
              <ResultText code={operation.result_code} model={operation.model} />
            </TableCell>
            <TableCell className="text-xs">{formats.exact(operation.started_at)}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function Updates({ data }: { data: WorkerDetail }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  if (data.update_attempts.length === 0) return <Empty section="updates" />;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>{t("pleiades.detail.activity.version")}</TableHead>
          <TableHead>{t("pleiades.common.state")}</TableHead>
          <TableHead>{t("pleiades.detail.activity.result")}</TableHead>
          <TableHead>{t("pleiades.detail.activity.started")}</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {data.update_attempts.map((attempt) => (
          <TableRow key={`${attempt.target_version}-${attempt.started_at}`}>
            <TableCell>{attempt.target_version}</TableCell>
            <TableCell>{t(`pleiades.updateState.${attempt.state}` as ParseKeys, { defaultValue: attempt.state })}</TableCell>
            <TableCell className="text-xs">{attempt.result_code ?? "-"}</TableCell>
            <TableCell className="text-xs">{formats.exact(attempt.started_at)}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

export default function WorkerActivityTab({ data }: { data: WorkerDetail }) {
  const { t } = useTranslation();
  const [section, setSection] = useQueryState("section", parseAsStringLiteral(ACTIVITY_SECTIONS).withDefault("jobs"));
  return (
    <div className="flex flex-col gap-4">
      <div role="group" aria-label={t("pleiades.detail.activity.filter")} className="flex gap-2">
        {ACTIVITY_SECTIONS.map((value) => (
          <button
            key={value}
            type="button"
            aria-pressed={section === value}
            onClick={() => void setSection(value === "jobs" ? null : value)}
            className={`rounded-full border px-3 py-1 text-sm ${section === value ? "border-primary bg-primary text-primary-foreground" : "border-border"}`}
          >
            {t(`pleiades.detail.activity.sections.${value}`)}
          </button>
        ))}
      </div>
      {section === "jobs" && <Jobs data={data} />}
      {section === "operations" && <Operations data={data} />}
      {section === "updates" && <Updates data={data} />}
    </div>
  );
}
