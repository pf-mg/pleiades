"use client";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { usePleiadesChange } from "@/lib/pleiades/api";
import type { WorkerDetail } from "@/lib/pleiades/types";
import { benchmarkRequestPath } from "@/lib/pleiades/workerDetailLogic";
import MeasurementTables from "./MeasurementTables";
import { FIELD_CLASS, Field } from "./PleiadesShared";
import WorkerErrorNote from "./WorkerErrorNote";

export default function WorkerMeasurementsTab({ workerId, data }: { workerId: string; data: WorkerDetail }) {
  const { t } = useTranslation();
  const change = usePleiadesChange();
  const [model, setModel] = useState("");
  const installed = data.models.filter((row) => row.installed).map((row) => row.model);
  return (
    <div className="flex flex-col gap-4">
      <form
        aria-label={t("pleiades.benchmarks.requestForm")}
        className="flex flex-wrap items-end gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          change.mutate({ method: "POST", path: benchmarkRequestPath(workerId), body: { model } });
        }}
      >
        <Field label={t("pleiades.common.model")} htmlFor="measure-model">
          <select id="measure-model" className={FIELD_CLASS} value={model} onChange={(event) => setModel(event.target.value)}>
            <option value="">-</option>
            {installed.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </Field>
        <Button type="submit" disabled={!model || change.isPending || !data.worker.connected}>
          {t("pleiades.detail.measurements.request")}
        </Button>
        {change.isSuccess && <p className="text-sm text-muted-foreground">{t("pleiades.benchmarks.requested")}</p>}
      </form>
      {installed.length === 0 && <p className="text-xs text-muted-foreground">{t("pleiades.detail.measurements.noInstalled")}</p>}
      <WorkerErrorNote error={change.error} />
      <MeasurementTables benchmarks={data.measurements} />
    </div>
  );
}
