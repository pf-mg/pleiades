"use client";
import { CircleX } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { fastestWorker, groupBenchmarks } from "@/lib/pleiades/logic";
import type { Benchmark } from "@/lib/pleiades/types";
import { modelLabel } from "@/lib/pleiades/modelLabel";
import { usePanelFormats } from "./usePanelFormats";

function Cell({ b }: { b: Benchmark | undefined }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  if (!b) return <TableCell>-</TableCell>;
  if (!b.fits) {
    return (
      <TableCell className="text-xs">
        <span className="inline-flex items-center gap-1">
          <CircleX aria-hidden="true" className="size-3.5" />
          {t("pleiades.benchmarks.doesNotFit", { free: formats.number(b.peak_vram_gb) })}
        </span>
      </TableCell>
    );
  }
  return (
    <TableCell className="text-xs">
      <div className="font-medium">{t("pleiades.benchmarks.tps", { value: formats.number(b.tokens_per_second) })}</div>
      <div>{t("pleiades.benchmarks.ttft", { p50: formats.number(b.ttft_p50_ms, 0), p95: formats.number(b.ttft_p95_ms, 0) })}</div>
      <div>{t("pleiades.benchmarks.vram", { value: formats.number(b.peak_vram_gb) })}</div>
    </TableCell>
  );
}

export default function MeasurementTables({ benchmarks }: { benchmarks: readonly Benchmark[] }) {
  const { t } = useTranslation();
  const groups = groupBenchmarks(benchmarks);
  if (groups.length === 0) return <p className="text-sm text-muted-foreground">{t("pleiades.benchmarks.empty")}</p>;
  return (
    <>
      {groups.map((group) => (
        <div key={group.model} className="flex flex-col gap-2">
          <h3 className="font-medium">{modelLabel(group.model)}</h3>
          <div className="overflow-x-auto">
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
                        <span className="ml-2 text-xs font-semibold">{t("pleiades.benchmarks.fastest")}</span>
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
        </div>
      ))}
    </>
  );
}
