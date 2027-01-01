"use client";

import type { ParseKeys } from "i18next";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { usePleiadesQuery } from "@/lib/pleiades/api";
import type { AutoChoices } from "@/lib/pleiades/types";
import { modelLabel } from "@/lib/pleiades/modelLabel";
import { FIELD_CLASS, Field, QueryBoundary, Section, useNumberFormat } from "./PleiadesShared";

const PERIODS = [7, 30, 90] as const;

function Bars({ rows, label }: { rows: { key: string; label: string; count: number }[]; label: string }) {
  const max = Math.max(1, ...rows.map((r) => r.count));
  return (
    <ul aria-label={label} className="flex flex-col gap-2">
      {rows.map((row) => (
        <li key={row.key} className="flex items-center gap-3 text-sm">
          <span className="w-44 shrink-0 truncate">{row.label}</span>
          <div className="h-3 flex-1 rounded bg-muted">
            <div className="h-full rounded bg-primary" style={{ width: `${(row.count / max) * 100}%` }} />
          </div>
          <span className="w-12 text-right tabular-nums">{row.count}</span>
        </li>
      ))}
    </ul>
  );
}

function Distribution({ data }: { data: AutoChoices }) {
  const { t } = useTranslation();
  const number = useNumberFormat(0);
  if (data.total === 0) return <p className="text-sm text-muted-foreground">{t("pleiades.auto.empty")}</p>;
  return (
    <>
      <p className="text-sm">{t("pleiades.auto.summary", { total: number(data.total), downgraded: number(data.downgraded) })}</p>
      <Section id="auto-tier" title={t("pleiades.auto.byTier")}>
        <Bars
          label={t("pleiades.auto.byTier")}
          rows={data.by_tier.map((r) => ({ key: String(r.tier), label: t(`pleiades.tiers.${r.tier}` as ParseKeys), count: r.count }))}
        />
      </Section>
      <Section id="auto-model" title={t("pleiades.auto.byModel")}>
        <Bars label={t("pleiades.auto.byModel")} rows={data.by_model.map((r) => ({ key: r.model, label: modelLabel(r.model), count: r.count }))} />
      </Section>
      <Section id="auto-detail" title={t("pleiades.auto.detail")}>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{t("pleiades.auto.tier")}</TableHead>
              <TableHead>{t("pleiades.common.model")}</TableHead>
              <TableHead>{t("pleiades.auto.downgraded")}</TableHead>
              <TableHead>{t("pleiades.auto.count")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.choices.map((row) => (
              <TableRow key={`${row.tier}/${row.model}/${row.downgraded}`}>
                <TableCell>{t(`pleiades.tiers.${row.tier}` as ParseKeys)}</TableCell>
                <TableCell>{modelLabel(row.model)}</TableCell>
                <TableCell>{row.downgraded ? t("pleiades.common.yes") : t("pleiades.common.no")}</TableCell>
                <TableCell>{number(row.count)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Section>
    </>
  );
}

export default function AutoScreen() {
  const { t } = useTranslation();
  const [days, setDays] = useState<number>(7);
  const choices = usePleiadesQuery<AutoChoices>(`/pleiades/admin/auto?days=${days}`);
  return (
    <>
      <Field label={t("pleiades.auto.period")} htmlFor="auto-period">
        <select id="auto-period" className={`${FIELD_CLASS} w-48`} value={days} onChange={(event) => setDays(Number(event.target.value))}>
          {PERIODS.map((p) => (
            <option key={p} value={p}>
              {t("pleiades.auto.lastDays", { count: p })}
            </option>
          ))}
        </select>
      </Field>
      <QueryBoundary query={choices}>{(data) => <Distribution data={data} />}</QueryBoundary>
    </>
  );
}
