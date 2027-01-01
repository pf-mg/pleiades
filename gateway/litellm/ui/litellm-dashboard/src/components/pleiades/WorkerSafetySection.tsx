"use client";
import type { ParseKeys } from "i18next";
import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { usePleiadesQuery } from "@/lib/pleiades/api";
import type { DetailWorker, WorkerSafetyEvents } from "@/lib/pleiades/types";
import { SAFETY_OK, detailPairs, isSafetyKnown, safetyEventsPath, safetyStateOf } from "@/lib/pleiades/workerControlLogic";
import { QueryBoundary } from "./PleiadesShared";
import { usePanelFormats } from "./usePanelFormats";

const EVENTS_REFETCH_SECONDS = 30;

function SafetyState({ worker }: { worker: DetailWorker }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const state = safetyStateOf(worker.safety_state);
  return (
    <div className="flex flex-wrap items-center gap-3" data-testid="safety-state">
      <span className="text-sm text-muted-foreground">{t("pleiades.workerAdmin.safety.state")}</span>
      <Badge variant={state === SAFETY_OK ? "default" : "destructive"}>
        {isSafetyKnown(state) ? t(`pleiades.workerAdmin.safety.states.${state}` as ParseKeys) : state}
      </Badge>
      <span className="text-xs text-muted-foreground">
        {worker.safety_updated_at ? t("pleiades.workerAdmin.safety.updatedAt", { when: formats.exact(worker.safety_updated_at) }) : t("pleiades.workerAdmin.safety.neverReported")}
      </span>
    </div>
  );
}

function Events({ data }: { data: WorkerSafetyEvents }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  if (data.events.length === 0) return <p className="text-sm text-muted-foreground">{t("pleiades.workerAdmin.safety.noEvents")}</p>;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>{t("pleiades.workerAdmin.safety.when")}</TableHead>
          <TableHead>{t("pleiades.workerAdmin.safety.kind")}</TableHead>
          <TableHead>{t("pleiades.common.model")}</TableHead>
          <TableHead>{t("pleiades.workerAdmin.safety.detail")}</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {data.events.map((event) => (
          <TableRow key={event.id} data-testid="safety-event">
            <TableCell className="text-xs">{formats.exact(event.created_at)}</TableCell>
            <TableCell className="font-mono text-xs">{event.kind}</TableCell>
            <TableCell>{event.model ?? "-"}</TableCell>
            <TableCell className="text-xs">{detailPairs(event.detail).map(([key, value]) => `${key}: ${value}`).join(", ") || "-"}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

export default function WorkerSafetySection({ worker }: { worker: DetailWorker }) {
  const { t } = useTranslation();
  const events = usePleiadesQuery<WorkerSafetyEvents>(safetyEventsPath(worker.id), { refetchSeconds: EVENTS_REFETCH_SECONDS });
  return (
    <div className="flex flex-col gap-3">
      <SafetyState worker={worker} />
      <h4 className="text-sm font-medium">{t("pleiades.workerAdmin.safety.recent")}</h4>
      <QueryBoundary query={events}>{(data) => <Events data={data} />}</QueryBoundary>
    </div>
  );
}
