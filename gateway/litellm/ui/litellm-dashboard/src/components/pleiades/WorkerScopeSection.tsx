"use client";
import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { usePleiadesChange, usePleiadesQuery } from "@/lib/pleiades/api";
import type { WorkerScope } from "@/lib/pleiades/types";
import {
  DEFAULT_WINDOW,
  MAX_WINDOWS,
  WEEKDAYS,
  addScopeRow,
  canSaveSchedule,
  checkNewModel,
  draftsOf,
  invalidConcurrencyModels,
  schedulePath,
  schedulePayload,
  scheduleChanged,
  scopePath,
  scopePayload,
  scopeRows,
  setRowAuthorized,
  setRowConcurrency,
  windowIssues,
  type ScopeRow,
  type WindowDraft,
} from "@/lib/pleiades/workerControlLogic";
import { FIELD_CLASS, QueryBoundary } from "./PleiadesShared";
import WorkerErrorNote from "./WorkerErrorNote";

function ScopeForm({ workerId, data, knownModels }: { workerId: string; data: WorkerScope; knownModels: string[] }) {
  const { t } = useTranslation();
  const change = usePleiadesChange();
  const saved = scopeRows(data.models, knownModels);
  const [rows, setRows] = useState<ScopeRow[]>(saved);
  const [newModel, setNewModel] = useState("");
  const invalid = new Set(invalidConcurrencyModels(rows));
  const payload = scopePayload(rows, saved);
  const newCheck = checkNewModel(rows, newModel);
  return (
    <form
      aria-label={t("pleiades.workerAdmin.scope.form")}
      className="flex flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (payload) change.mutate({ method: "PUT", path: scopePath(workerId), body: payload });
      }}
    >
      <p className="text-sm text-muted-foreground">{t("pleiades.workerAdmin.scope.help")}</p>
      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t("pleiades.workerAdmin.scope.empty")}</p>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{t("pleiades.common.model")}</TableHead>
              <TableHead>{t("pleiades.workerAdmin.scope.authorized")}</TableHead>
              <TableHead>{t("pleiades.workerAdmin.scope.concurrency")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((row) => (
              <TableRow key={row.model} data-testid="scope-row">
                <TableCell>
                  {row.model}
                  {!row.stored && <span className="ml-2 text-xs text-muted-foreground">{t("pleiades.workerAdmin.scope.notSet")}</span>}
                </TableCell>
                <TableCell>
                  <Switch
                    checked={row.authorized}
                    onCheckedChange={(on) => setRows(setRowAuthorized(rows, row.model, on))}
                    aria-label={t("pleiades.workerAdmin.scope.authorizeSwitch", { model: row.model })}
                  />
                </TableCell>
                <TableCell>
                  <input
                    inputMode="numeric"
                    className={`${FIELD_CLASS} w-28`}
                    value={row.concurrency}
                    placeholder={t("pleiades.workerAdmin.scope.noLimit")}
                    aria-label={t("pleiades.workerAdmin.scope.concurrencyFor", { model: row.model })}
                    aria-invalid={invalid.has(row.model)}
                    onChange={(event) => setRows(setRowConcurrency(rows, row.model, event.target.value))}
                  />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {invalid.size > 0 && <p role="alert" className="text-sm text-destructive">{t("pleiades.workerAdmin.scope.concurrencyInvalid")}</p>}
      <div className="flex flex-wrap items-end gap-2">
        <input
          className={`${FIELD_CLASS} w-64`}
          value={newModel}
          autoComplete="off"
          aria-label={t("pleiades.workerAdmin.scope.newModel")}
          onChange={(event) => setNewModel(event.target.value)}
        />
        <Button
          type="button"
          variant="outline"
          disabled={newCheck !== "valid"}
          onClick={() => {
            setRows(addScopeRow(rows, newModel));
            setNewModel("");
          }}
        >
          <Plus aria-hidden="true" />
          {t("pleiades.workerAdmin.scope.addModel")}
        </Button>
      </div>
      {newCheck === "duplicate" && <p className="text-xs text-muted-foreground">{t("pleiades.workerAdmin.scope.duplicate")}</p>}
      <div>
        <Button type="submit" disabled={payload === null || change.isPending}>
          {t("pleiades.workerAdmin.scope.save")}
        </Button>
      </div>
      <WorkerErrorNote error={change.error} />
    </form>
  );
}

function ScheduleForm({ workerId, data }: { workerId: string; data: WorkerScope }) {
  const { t } = useTranslation();
  const change = usePleiadesChange();
  const [drafts, setDrafts] = useState<WindowDraft[]>(draftsOf(data.schedule));
  const issues = windowIssues(drafts);
  const payload = schedulePayload(drafts);
  const update = (index: number, patch: Partial<WindowDraft>) => setDrafts(drafts.map((draft, at) => (at === index ? { ...draft, ...patch } : draft)));
  return (
    <form
      aria-label={t("pleiades.workerAdmin.schedule.form")}
      className="flex flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (payload) change.mutate({ method: "PUT", path: schedulePath(workerId), body: payload });
      }}
    >
      <p className="text-sm text-muted-foreground">{t("pleiades.workerAdmin.schedule.help")}</p>
      {drafts.length === 0 && <p className="text-sm text-muted-foreground">{t("pleiades.workerAdmin.schedule.empty")}</p>}
      {drafts.map((draft, index) => (
        <div key={index} role="group" aria-label={t("pleiades.workerAdmin.schedule.window", { n: index + 1 })} className="flex flex-wrap items-end gap-2">
          <select
            className={`${FIELD_CLASS} w-40`}
            value={draft.weekday}
            aria-label={t("pleiades.workerAdmin.schedule.weekdayOf", { n: index + 1 })}
            onChange={(event) => update(index, { weekday: Number(event.target.value) })}
          >
            {WEEKDAYS.map((day) => (
              <option key={day} value={day}>
                {t(`pleiades.workerAdmin.schedule.weekdays.${day}`)}
              </option>
            ))}
          </select>
          <input className={`${FIELD_CLASS} w-24`} value={draft.start} aria-label={t("pleiades.workerAdmin.schedule.startOf", { n: index + 1 })} onChange={(event) => update(index, { start: event.target.value })} />
          <input className={`${FIELD_CLASS} w-24`} value={draft.end} aria-label={t("pleiades.workerAdmin.schedule.endOf", { n: index + 1 })} onChange={(event) => update(index, { end: event.target.value })} />
          <Button type="button" variant="outline" size="icon" aria-label={t("pleiades.workerAdmin.schedule.remove", { n: index + 1 })} onClick={() => setDrafts(drafts.filter((_, at) => at !== index))}>
            <Trash2 aria-hidden="true" />
          </Button>
          {issues[index] && (
            <span role="alert" className="text-sm text-destructive">
              {t(`pleiades.workerAdmin.schedule.issues.${issues[index]}`)}
            </span>
          )}
        </div>
      ))}
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" disabled={drafts.length >= MAX_WINDOWS} onClick={() => setDrafts([...drafts, DEFAULT_WINDOW])}>
          <Plus aria-hidden="true" />
          {t("pleiades.workerAdmin.schedule.add")}
        </Button>
        <Button type="submit" disabled={!canSaveSchedule(drafts) || !scheduleChanged(drafts, data.schedule) || change.isPending}>
          {t("pleiades.workerAdmin.schedule.save")}
        </Button>
      </div>
      <WorkerErrorNote error={change.error} />
    </form>
  );
}

export function WorkerScopeSection({ workerId, knownModels }: { workerId: string; knownModels: string[] }) {
  const scope = usePleiadesQuery<WorkerScope>(scopePath(workerId));
  return <QueryBoundary query={scope}>{(data) => <ScopeForm key={JSON.stringify(data.models)} workerId={workerId} data={data} knownModels={knownModels} />}</QueryBoundary>;
}

export function WorkerScheduleSection({ workerId }: { workerId: string }) {
  const scope = usePleiadesQuery<WorkerScope>(scopePath(workerId));
  return <QueryBoundary query={scope}>{(data) => <ScheduleForm key={JSON.stringify(data.schedule)} workerId={workerId} data={data} />}</QueryBoundary>;
}
