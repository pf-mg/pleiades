"use client";

import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { usePleiadesChange, usePleiadesQuery } from "@/lib/pleiades/api";
import { fastestWorker, groupBenchmarks } from "@/lib/pleiades/logic";
import type { Benchmark, Cluster } from "@/lib/pleiades/types";
import { ErrorNote, FIELD_CLASS, Field, QueryBoundary, Section, useNumberFormat } from "./PleiadesShared";

function MeasurementRequest({ cluster, models }: { cluster: Cluster; models: string[] }) {
  const { t } = useTranslation();
  const change = usePleiadesChange();
  const [workerId, setWorkerId] = useState("");
  const [model, setModel] = useState("");
  const connected = cluster.workers.filter((w) => w.connected);
  return (
    <form
      aria-label={t("pleiades.benchmarks.requestForm")}
      className="flex flex-wrap items-end gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        change.mutate({ method: "POST", path: `/pleiades/admin/workers/${encodeURIComponent(workerId)}/benchmarks`, body: { model } });
      }}
    >
      <Field label={t("pleiades.common.worker")} htmlFor="benchmark-worker">
        <select id="benchmark-worker" className={FIELD_CLASS} value={workerId} onChange={(event) => setWorkerId(event.target.value)}>
          <option value="">-</option>
          {connected.map((w) => (
            <option key={w.id} value={w.id}>
              {w.name}
            </option>
          ))}
        </select>
      </Field>
      <Field label={t("pleiades.common.model")} htmlFor="benchmark-model">
        <input id="benchmark-model" list="benchmark-models" className={FIELD_CLASS} value={model} onChange={(event) => setModel(event.target.value)} />
        <datalist id="benchmark-models">
          {models.map((m) => (
            <option key={m} value={m} />
          ))}
        </datalist>
      </Field>
      <Button type="submit" disabled={!workerId || !model.trim() || change.isPending}>
        {t("pleiades.benchmarks.request")}
      </Button>
      {change.isSuccess && <p className="text-sm text-muted-foreground">{t("pleiades.benchmarks.requested")}</p>}
      <ErrorNote error={change.error} />
    </form>
  );
}

function Cell({ b }: { b: Benchmark | undefined }) {
  const { t } = useTranslation();
  const number = useNumberFormat();
  if (!b) return <TableCell>-</TableCell>;
  if (!b.fits) {
    return <TableCell className="text-xs text-destructive">{t("pleiades.benchmarks.doesNotFit", { free: number(b.peak_vram_gb) })}</TableCell>;
  }
  return (
    <TableCell className="text-xs">
      <div className="font-medium">{t("pleiades.benchmarks.tps", { value: number(b.tokens_per_second) })}</div>
      <div>{t("pleiades.benchmarks.ttft", { p50: number(b.ttft_p50_ms, 0), p95: number(b.ttft_p95_ms, 0) })}</div>
      <div>{t("pleiades.benchmarks.vram", { value: number(b.peak_vram_gb) })}</div>
    </TableCell>
  );
}

function Comparison({ benchmarks }: { benchmarks: Benchmark[] }) {
  const { t } = useTranslation();
  const groups = groupBenchmarks(benchmarks);
  if (groups.length === 0) return <p className="text-sm text-muted-foreground">{t("pleiades.benchmarks.empty")}</p>;
  return (
    <>
      {groups.map((group) => (
        <div key={group.model} className="flex flex-col gap-2">
          <h3 className="font-medium">{group.model}</h3>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{t("pleiades.common.worker")}</TableHead>
                {group.levels.map((level) => (
                  <TableHead key={level}>{t("pleiades.benchmarks.concurrency", { level })}</TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {group.rows.map((row) => (
                <TableRow key={row.key}>
                  <TableCell>
                    {row.worker} <span className="text-xs text-muted-foreground">({row.runtime})</span>
                    {group.levels.some((level) => fastestWorker(group, level) === row.key) && (
                      <span className="ml-2 text-xs font-medium text-primary">{t("pleiades.benchmarks.fastest")}</span>
                    )}
                  </TableCell>
                  {group.levels.map((level) => (
                    <Cell key={level} b={row.levels.get(level)} />
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      ))}
    </>
  );
}

export default function BenchmarksScreen() {
  const { t } = useTranslation();
  const benchmarks = usePleiadesQuery<{ benchmarks: Benchmark[] }>("/pleiades/admin/benchmarks");
  const cluster = usePleiadesQuery<Cluster>("/pleiades/admin/cluster");
  return (
    <>
      {cluster.data && (
        <Section id="benchmarks-request" title={t("pleiades.benchmarks.requestTitle")}>
          <MeasurementRequest cluster={cluster.data} models={[...new Set(cluster.data.workers.flatMap((w) => w.models.map((m) => m.model)))]} />
        </Section>
      )}
      <Section id="benchmarks-results" title={t("pleiades.benchmarks.results")}>
        <QueryBoundary query={benchmarks}>{(data) => <Comparison benchmarks={data.benchmarks} />}</QueryBoundary>
      </Section>
    </>
  );
}
