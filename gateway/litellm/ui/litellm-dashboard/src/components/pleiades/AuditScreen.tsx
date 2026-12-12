"use client";

import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { usePleiadesQuery } from "@/lib/pleiades/api";
import { auditQuery } from "@/lib/pleiades/logic";
import type { AuditPage } from "@/lib/pleiades/types";
import { FIELD_CLASS, Field, QueryBoundary, useDateFormat } from "./PleiadesShared";

const NO_FILTERS = { actor: "", action: "", since: "", until: "" };

function Records({ page }: { page: AuditPage }) {
  const { t } = useTranslation();
  const date = useDateFormat();
  if (!page.available) return <p className="text-sm text-muted-foreground">{t("pleiades.audit.unavailable")}</p>;
  if (page.records.length === 0) return <p className="text-sm text-muted-foreground">{t("pleiades.audit.empty")}</p>;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>{t("pleiades.audit.when")}</TableHead>
          <TableHead>{t("pleiades.audit.who")}</TableHead>
          <TableHead>{t("pleiades.audit.action")}</TableHead>
          <TableHead>{t("pleiades.audit.target")}</TableHead>
          <TableHead>{t("pleiades.audit.origin")}</TableHead>
          <TableHead>{t("pleiades.audit.result")}</TableHead>
          <TableHead>{t("pleiades.audit.details")}</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {page.records.map((record) => (
          <TableRow key={record.id}>
            <TableCell className="text-xs">{date(record.at)}</TableCell>
            <TableCell>{record.actor}</TableCell>
            <TableCell className="font-mono text-xs">{record.action}</TableCell>
            <TableCell>{record.target}</TableCell>
            <TableCell>{record.origin_ip}</TableCell>
            <TableCell>{record.result}</TableCell>
            <TableCell className="font-mono text-xs">{Object.keys(record.details).length ? JSON.stringify(record.details) : "-"}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

export default function AuditScreen() {
  const { t } = useTranslation();
  const [draft, setDraft] = useState(NO_FILTERS);
  const [applied, setApplied] = useState(NO_FILTERS);
  const page = usePleiadesQuery<AuditPage>(auditQuery(applied));
  const bind = (key: keyof typeof NO_FILTERS) => ({
    value: draft[key],
    onChange: (event: { target: { value: string } }) => setDraft((current) => ({ ...current, [key]: event.target.value })),
  });
  return (
    <>
      <form
        aria-label={t("pleiades.audit.filters")}
        className="flex flex-wrap items-end gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          setApplied(draft);
        }}
      >
        <Field label={t("pleiades.audit.who")} htmlFor="audit-actor">
          <input id="audit-actor" className={FIELD_CLASS} {...bind("actor")} />
        </Field>
        <Field label={t("pleiades.audit.action")} htmlFor="audit-action">
          <input id="audit-action" className={FIELD_CLASS} placeholder="model.state_changed" {...bind("action")} />
        </Field>
        <Field label={t("pleiades.audit.since")} htmlFor="audit-since">
          <input id="audit-since" type="datetime-local" className={FIELD_CLASS} {...bind("since")} />
        </Field>
        <Field label={t("pleiades.audit.until")} htmlFor="audit-until">
          <input id="audit-until" type="datetime-local" className={FIELD_CLASS} {...bind("until")} />
        </Field>
        <Button type="submit">{t("pleiades.audit.filter")}</Button>
        <Button
          type="button"
          variant="outline"
          onClick={() => {
            setDraft(NO_FILTERS);
            setApplied(NO_FILTERS);
          }}
        >
          {t("pleiades.audit.clear")}
        </Button>
      </form>
      <QueryBoundary query={page}>{(data) => <Records page={data} />}</QueryBoundary>
    </>
  );
}
