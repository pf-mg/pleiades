"use client";

import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { usePleiadesChange, usePleiadesQuery } from "@/lib/pleiades/api";
import {
  BACKENDS_PATH,
  BACKEND_KINDS,
  EMPTY_NEW_INSTANCE,
  STATE_AVAILABLE,
  STATE_BLOCKED,
  backendPath,
  canAddInstance,
  canApprove,
  canBlock,
  formOf,
  instanceModelsPath,
  instancePath,
  instanceSyncPath,
  instancesPath,
  newInstancePayload,
  updatePayload,
  type InstanceForm,
  type NewInstanceForm,
} from "@/lib/pleiades/backendsLogic";
import type { Backend, BackendInstance, BackendInstanceResult, BackendKind, Backends } from "@/lib/pleiades/types";
import { ErrorNote, FIELD_CLASS, Field, QueryBoundary, Section, StateBadge, useDateFormat } from "./PleiadesShared";

type Removal = { kind: "backend"; backend: Backend } | { kind: "instance"; backend: Backend; instance: BackendInstance };

function InsecureChannelWarning({ url }: { url: string }) {
  const { t } = useTranslation();
  return (
    <Alert role="note" aria-label={t("pleiades.backends.insecureTitle")}>
      <AlertDescription>{t("pleiades.backends.insecureBody", { url })}</AlertDescription>
    </Alert>
  );
}

function KindSelect({ id, value, onChange }: { id: string; value: BackendKind; onChange: (kind: BackendKind) => void }) {
  const { t } = useTranslation();
  return (
    <select id={id} className={FIELD_CLASS} value={value} onChange={(event) => onChange(event.target.value as BackendKind)}>
      {BACKEND_KINDS.map((kind) => (
        <option key={kind} value={kind}>
          {t(`pleiades.backends.kinds.${kind}`)}
        </option>
      ))}
    </select>
  );
}

function AddInstanceForm({ backend }: { backend: Backend }) {
  const { t } = useTranslation();
  const change = usePleiadesChange<BackendInstanceResult>();
  const [form, setForm] = useState<NewInstanceForm>(EMPTY_NEW_INSTANCE);
  const id = `new-instance-${backend.id}`;
  return (
    <form
      aria-label={t("pleiades.backends.addInstanceForm", { name: backend.name })}
      className="flex flex-wrap items-end gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        change.mutate(
          { method: "POST", path: instancesPath(backend.id), body: newInstancePayload(form) },
          { onSuccess: () => setForm({ ...form, baseUrl: "", apiKey: "" }) },
        );
      }}
    >
      <Field label={t("pleiades.backends.kind")} htmlFor={`${id}-kind`}>
        <KindSelect id={`${id}-kind`} value={form.kind} onChange={(kind) => setForm({ ...form, kind })} />
      </Field>
      <Field label={t("pleiades.backends.baseUrl")} htmlFor={`${id}-url`}>
        <input id={`${id}-url`} className={FIELD_CLASS} placeholder="https://" value={form.baseUrl} onChange={(event) => setForm({ ...form, baseUrl: event.target.value })} />
      </Field>
      <Field label={t("pleiades.backends.concurrency")} htmlFor={`${id}-limit`}>
        <input id={`${id}-limit`} className={FIELD_CLASS} inputMode="numeric" value={form.concurrency} onChange={(event) => setForm({ ...form, concurrency: event.target.value })} />
      </Field>
      <Field label={t("pleiades.backends.apiKey")} htmlFor={`${id}-key`}>
        <input id={`${id}-key`} type="password" autoComplete="off" className={FIELD_CLASS} value={form.apiKey} onChange={(event) => setForm({ ...form, apiKey: event.target.value })} />
      </Field>
      <Button type="submit" disabled={!canAddInstance(form) || change.isPending}>
        {t("pleiades.backends.addInstance")}
      </Button>
      <div className="w-full">
        <ErrorNote error={change.error} />
        {change.data?.sync?.error && <p className="text-sm text-muted-foreground">{t("pleiades.backends.syncFailed", { error: change.data.sync.error })}</p>}
      </div>
    </form>
  );
}

function EditInstanceForm({ backend, instance, onDone }: { backend: Backend; instance: BackendInstance; onDone: () => void }) {
  const { t } = useTranslation();
  const change = usePleiadesChange<BackendInstanceResult>();
  const [form, setForm] = useState<InstanceForm>(formOf(instance));
  const id = `edit-instance-${instance.id}`;
  const payload = updatePayload(instance, form);
  return (
    <form
      aria-label={t("pleiades.backends.editInstanceForm", { url: instance.base_url })}
      className="flex flex-wrap items-end gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        change.mutate({ method: "PUT", path: instancePath(backend.id, instance.id), body: payload }, { onSuccess: onDone });
      }}
    >
      <Field label={t("pleiades.backends.baseUrl")} htmlFor={`${id}-url`}>
        <input id={`${id}-url`} className={FIELD_CLASS} value={form.baseUrl} onChange={(event) => setForm({ ...form, baseUrl: event.target.value })} />
      </Field>
      <Field label={t("pleiades.backends.concurrency")} htmlFor={`${id}-limit`}>
        <input id={`${id}-limit`} className={FIELD_CLASS} inputMode="numeric" value={form.concurrency} onChange={(event) => setForm({ ...form, concurrency: event.target.value })} />
      </Field>
      <Field label={t("pleiades.backends.newApiKey")} htmlFor={`${id}-key`}>
        <input id={`${id}-key`} type="password" autoComplete="off" className={FIELD_CLASS} value={form.apiKey} onChange={(event) => setForm({ ...form, apiKey: event.target.value })} />
      </Field>
      {instance.has_api_key && (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={form.removeKey} onChange={(event) => setForm({ ...form, removeKey: event.target.checked })} />
          {t("pleiades.backends.removeKey")}
        </label>
      )}
      <Button type="submit" disabled={Object.keys(payload).length === 0 || change.isPending}>
        {t("pleiades.common.save")}
      </Button>
      <Button type="button" variant="outline" onClick={onDone}>
        {t("pleiades.common.cancel")}
      </Button>
      <div className="w-full">
        <ErrorNote error={change.error} />
      </div>
    </form>
  );
}

function ModelsTable({ backend, instance }: { backend: Backend; instance: BackendInstance }) {
  const { t } = useTranslation();
  const change = usePleiadesChange();
  const [reason, setReason] = useState("");
  const set = (model: string, state: string, why?: string) =>
    change.mutate({ method: "PUT", path: instanceModelsPath(backend.id, instance.id), body: { model, state, reason: why } });
  if (instance.models.length === 0) return <p className="text-sm text-muted-foreground">{t("pleiades.backends.noModels")}</p>;
  return (
    <div className="flex flex-col gap-2">
      <Field label={t("pleiades.backends.blockReason")} htmlFor={`reason-${instance.id}`}>
        <input id={`reason-${instance.id}`} className={FIELD_CLASS} value={reason} onChange={(event) => setReason(event.target.value)} />
      </Field>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>{t("pleiades.common.model")}</TableHead>
            <TableHead>{t("pleiades.backends.context")}</TableHead>
            <TableHead>{t("pleiades.common.state")}</TableHead>
            <TableHead>{t("pleiades.common.actions")}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {instance.models.map((entry) => (
            <TableRow key={entry.model}>
              <TableCell className="font-mono">{entry.model}</TableCell>
              <TableCell>{entry.max_model_len ?? "-"}</TableCell>
              <TableCell>{entry.state ? <StateBadge group="modelState" state={entry.state} /> : "-"}</TableCell>
              <TableCell className="flex gap-2">
                <Button size="sm" disabled={!canApprove(entry.state) || change.isPending} aria-label={t("pleiades.backends.approveModel", { model: entry.model })} onClick={() => set(entry.model, STATE_AVAILABLE)}>
                  {t("pleiades.backends.approve")}
                </Button>
                <Button size="sm" variant="outline" disabled={!canBlock(entry.state, reason) || change.isPending} aria-label={t("pleiades.backends.blockModel", { model: entry.model })} onClick={() => set(entry.model, STATE_BLOCKED, reason.trim())}>
                  {t("pleiades.backends.block")}
                </Button>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <ErrorNote error={change.error} />
    </div>
  );
}

function InstanceCard({ backend, instance, onRemove }: { backend: Backend; instance: BackendInstance; onRemove: (removal: Removal) => void }) {
  const { t } = useTranslation();
  const date = useDateFormat();
  const sync = usePleiadesChange<BackendInstanceResult>();
  const [editing, setEditing] = useState(false);
  return (
    <div className="flex flex-col gap-3 rounded-md border p-3" role="group" aria-label={instance.base_url}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-sm">{instance.base_url}</span>
        <Badge variant="outline">{t(`pleiades.backends.kinds.${instance.kind}`)}</Badge>
        <Badge variant={instance.state === "available" ? "default" : "destructive"}>{t(`pleiades.backends.instanceState.${instance.state}`)}</Badge>
        {instance.insecure_channel && <Badge variant="destructive">{t("pleiades.backends.insecureBadge")}</Badge>}
      </div>
      {instance.insecure_channel && <InsecureChannelWarning url={instance.base_url} />}
      <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm md:grid-cols-4">
        <div>
          <dt className="text-xs text-muted-foreground">{t("pleiades.backends.apiKey")}</dt>
          <dd>{instance.has_api_key ? t("pleiades.backends.keyStored") : t("pleiades.backends.keyNone")}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">{t("pleiades.backends.concurrency")}</dt>
          <dd>{instance.concurrency_limit}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">{t("pleiades.backends.inFlight")}</dt>
          <dd>{instance.in_flight}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">{t("pleiades.backends.lastProbe")}</dt>
          <dd>{date(instance.last_probe_at)}</dd>
        </div>
      </dl>
      {instance.breaker_open && <p className="text-sm text-muted-foreground">{t("pleiades.backends.breakerOpen")}</p>}
      {instance.last_error && <p className="text-sm text-destructive">{t("pleiades.backends.lastError", { error: instance.last_error })}</p>}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="outline" disabled={sync.isPending} aria-label={t("pleiades.backends.syncNowFor", { url: instance.base_url })} onClick={() => sync.mutate({ method: "POST", path: instanceSyncPath(backend.id, instance.id) })}>
          {t("pleiades.backends.syncNow")}
        </Button>
        <Button size="sm" variant="outline" aria-label={t("pleiades.backends.editInstance", { url: instance.base_url })} onClick={() => setEditing(!editing)}>
          {t("pleiades.common.edit")}
        </Button>
        <Button size="sm" variant="destructive" aria-label={t("pleiades.backends.removeInstance", { url: instance.base_url })} onClick={() => onRemove({ kind: "instance", backend, instance })}>
          {t("pleiades.common.remove")}
        </Button>
      </div>
      {sync.data?.sync && (
        <p className="text-sm text-muted-foreground">
          {sync.data.sync.error
            ? t("pleiades.backends.syncFailed", { error: sync.data.sync.error })
            : t("pleiades.backends.syncDone", { added: sync.data.sync.added.length, removed: sync.data.sync.removed.length })}
        </p>
      )}
      <ErrorNote error={sync.error} />
      {editing && <EditInstanceForm backend={backend} instance={instance} onDone={() => setEditing(false)} />}
      <ModelsTable backend={backend} instance={instance} />
    </div>
  );
}

function RemovalDialog({ removal, onClose }: { removal: Removal; onClose: () => void }) {
  const { t } = useTranslation();
  const change = usePleiadesChange();
  const path = removal.kind === "backend" ? backendPath(removal.backend.id) : instancePath(removal.backend.id, removal.instance.id);
  return (
    <Alert variant="destructive" role="alertdialog" aria-label={t("pleiades.backends.confirmTitle")}>
      <AlertDescription className="flex flex-col gap-2">
        <span>
          {removal.kind === "backend"
            ? t("pleiades.backends.confirmBackend", { name: removal.backend.name })
            : t("pleiades.backends.confirmInstance", { url: removal.instance.base_url })}
        </span>
        <span className="flex gap-2">
          <Button variant="destructive" disabled={change.isPending} onClick={() => change.mutate({ method: "DELETE", path }, { onSuccess: onClose })}>
            {t("pleiades.backends.confirmRemove")}
          </Button>
          <Button variant="outline" onClick={onClose}>
            {t("pleiades.common.cancel")}
          </Button>
        </span>
        <ErrorNote error={change.error} />
      </AlertDescription>
    </Alert>
  );
}

function BackendCard({ backend, onRemove }: { backend: Backend; onRemove: (removal: Removal) => void }) {
  const { t } = useTranslation();
  return (
    <div className="flex flex-col gap-3 rounded-md border p-4" role="group" aria-label={backend.name}>
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-base font-semibold">{backend.name}</h3>
        <Button size="sm" variant="destructive" aria-label={t("pleiades.backends.removeBackend", { name: backend.name })} onClick={() => onRemove({ kind: "backend", backend })}>
          {t("pleiades.common.remove")}
        </Button>
      </div>
      {backend.instances.length === 0 && <p className="text-sm text-muted-foreground">{t("pleiades.backends.noInstances")}</p>}
      {backend.instances.map((instance) => (
        <InstanceCard key={instance.id} backend={backend} instance={instance} onRemove={onRemove} />
      ))}
      <AddInstanceForm backend={backend} />
    </div>
  );
}

function AddBackendForm() {
  const { t } = useTranslation();
  const change = usePleiadesChange();
  const [name, setName] = useState("");
  return (
    <form
      aria-label={t("pleiades.backends.addBackendForm")}
      className="flex flex-wrap items-end gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        change.mutate({ method: "POST", path: BACKENDS_PATH, body: { name: name.trim() } }, { onSuccess: () => setName("") });
      }}
    >
      <Field label={t("pleiades.backends.name")} htmlFor="backend-name">
        <input id="backend-name" className={FIELD_CLASS} value={name} onChange={(event) => setName(event.target.value)} />
      </Field>
      <Button type="submit" disabled={!name.trim() || change.isPending}>
        {t("pleiades.backends.addBackend")}
      </Button>
      <div className="w-full">
        <ErrorNote error={change.error} />
      </div>
    </form>
  );
}

export default function BackendsScreen() {
  const { t } = useTranslation();
  const list = usePleiadesQuery<Backends>(BACKENDS_PATH, { refetchSeconds: 15 });
  const [removal, setRemoval] = useState<Removal | null>(null);
  return (
    <>
      <Section id="backends-list" title={t("pleiades.backends.list")}>
        {removal && <RemovalDialog removal={removal} onClose={() => setRemoval(null)} />}
        <QueryBoundary query={list}>
          {(data) =>
            data.backends.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t("pleiades.backends.empty")}</p>
            ) : (
              <div className="flex flex-col gap-4">
                {data.backends.map((backend) => (
                  <BackendCard key={backend.id} backend={backend} onRemove={setRemoval} />
                ))}
              </div>
            )
          }
        </QueryBoundary>
      </Section>
      <Section id="backends-add" title={t("pleiades.backends.add")}>
        <AddBackendForm />
      </Section>
    </>
  );
}
