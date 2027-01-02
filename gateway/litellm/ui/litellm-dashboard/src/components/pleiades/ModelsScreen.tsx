"use client";

import type { ParseKeys } from "i18next";
import Link from "next/link";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { PleiadesApiError, usePleiadesChange, usePleiadesQuery } from "@/lib/pleiades/api";
import { optionsFromForm, optionsToForm, type LlamacppSettings } from "@/lib/pleiades/llamacppOptions";
import { parseOptionalNumber, requiredVram, workerHref } from "@/lib/pleiades/logic";
import { modelLabel } from "@/lib/pleiades/modelLabel";
import type { Benchmark, Catalog, CatalogModel, ModelRequests, Profile } from "@/lib/pleiades/types";
import { measurementSummary, uniqueWorkers, type LinkedWorker } from "@/lib/pleiades/workerDetailLogic";
import {
  ErrorNote,
  FIELD_CLASS,
  Field,
  QueryBoundary,
  Section,
  StateBadge,
  useDateFormat,
  useNumberFormat,
} from "./PleiadesShared";

const REASON_STATES = new Set(["unavailable", "blocked"]);

interface ProfileForm {
  model: string;
  family: string;
  size_b: string;
  quantization: string;
  context_window: string;
  vram: Record<string, string>;
  capabilities: Record<string, boolean>;
  tier: string;
  multiplier: string;
  llamacpp_build: string;
  llamacpp_options: Record<string, string>;
}

const emptyForm = (model: string): ProfileForm => ({
  model,
  family: "",
  size_b: "",
  quantization: "",
  context_window: "",
  vram: {},
  capabilities: {},
  tier: "1",
  multiplier: "1",
  llamacpp_build: "",
  llamacpp_options: {},
});

const formFromProfile = (model: string, profile: Profile | null, runtimes: string[]): ProfileForm => {
  if (!profile) return emptyForm(model);
  return {
    model,
    family: profile.family ?? "",
    size_b: profile.size_b === null ? "" : String(profile.size_b),
    quantization: profile.quantization ?? "",
    context_window: profile.context_window === null ? "" : String(profile.context_window),
    vram: Object.fromEntries(runtimes.map((r) => [r, requiredVram(profile, r)?.toString() ?? ""])),
    capabilities: { ...profile.capabilities },
    tier: String(profile.tier),
    multiplier: String(profile.multiplier),
    llamacpp_build: profile.llamacpp_build ?? "",
    llamacpp_options: optionsToForm(profile.llamacpp_options),
  };
};

function ProfileEditor({
  catalog,
  initial,
  onClose,
}: {
  catalog: Catalog;
  initial: ProfileForm;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const change = usePleiadesChange();
  const [form, setForm] = useState(initial);
  const [invalid, setInvalid] = useState(false);
  const isNew = initial.model === "";
  const llamacpp = usePleiadesQuery<LlamacppSettings>("/pleiades/admin/models/llamacpp").data;

  const save = () => {
    const size = parseOptionalNumber(form.size_b);
    const context = parseOptionalNumber(form.context_window);
    const multiplier = parseOptionalNumber(form.multiplier);
    const vram: Record<string, number> = {};
    let bad = size === "invalid" || context === "invalid" || multiplier === "invalid" || multiplier === null || !form.model.trim();
    for (const runtime of catalog.runtimes) {
      const value = parseOptionalNumber(form.vram[runtime] ?? "");
      if (value === "invalid") bad = true;
      else if (value !== null) vram[runtime] = value;
    }
    const llamacppOptions = optionsFromForm(form.llamacpp_options, llamacpp?.options ?? {});
    if (llamacppOptions === "invalid") bad = true;
    if (bad || llamacppOptions === "invalid" || size === "invalid" || context === "invalid" || multiplier === "invalid" || multiplier === null) {
      setInvalid(true);
      return;
    }
    setInvalid(false);
    change.mutate(
      {
        method: "PUT",
        path: "/pleiades/admin/models/profile",
        body: {
          model: form.model.trim(),
          family: form.family.trim() || null,
          size_b: size,
          quantization: form.quantization.trim() || null,
          context_window: context === null ? null : Math.round(context),
          vram_gb: vram,
          capabilities: form.capabilities,
          tier: Number(form.tier),
          multiplier,
          llamacpp_build: form.llamacpp_build || null,
          llamacpp_options: llamacppOptions,
        },
      },
      { onSuccess: onClose },
    );
  };

  const set = (key: keyof ProfileForm) => (event: { target: { value: string } }) =>
    setForm((current) => ({ ...current, [key]: event.target.value }));

  return (
    <form
      aria-label={t("pleiades.models.profileForm")}
      className="flex flex-col gap-3 rounded-md border border-border p-4"
      onSubmit={(event) => {
        event.preventDefault();
        save();
      }}
    >
      <div className="flex flex-wrap gap-3">
        <Field label={t("pleiades.common.model")} htmlFor="profile-model">
          <input id="profile-model" className={FIELD_CLASS} value={form.model} onChange={set("model")} readOnly={!isNew} />
        </Field>
        <Field label={t("pleiades.models.family")} htmlFor="profile-family">
          <input id="profile-family" className={FIELD_CLASS} value={form.family} onChange={set("family")} />
        </Field>
        <Field label={t("pleiades.models.size")} htmlFor="profile-size">
          <input id="profile-size" inputMode="decimal" className={FIELD_CLASS} value={form.size_b} onChange={set("size_b")} />
        </Field>
        <Field label={t("pleiades.models.quantization")} htmlFor="profile-quantization">
          <input id="profile-quantization" className={FIELD_CLASS} value={form.quantization} onChange={set("quantization")} />
        </Field>
        <Field label={t("pleiades.models.context")} htmlFor="profile-context">
          <input id="profile-context" inputMode="numeric" className={FIELD_CLASS} value={form.context_window} onChange={set("context_window")} />
        </Field>
      </div>
      <div className="flex flex-wrap gap-3">
        {catalog.runtimes.map((runtime) => (
          <Field key={runtime} label={t("pleiades.models.vramFor", { runtime })} htmlFor={`profile-vram-${runtime}`}>
            <input
              id={`profile-vram-${runtime}`}
              inputMode="decimal"
              className={FIELD_CLASS}
              value={form.vram[runtime] ?? ""}
              onChange={(event) => setForm((c) => ({ ...c, vram: { ...c.vram, [runtime]: event.target.value } }))}
            />
          </Field>
        ))}
        <Field label={t("pleiades.models.tier")} htmlFor="profile-tier">
          <select id="profile-tier" className={FIELD_CLASS} value={form.tier} onChange={set("tier")}>
            {[1, 2, 3, 4].map((tier) => (
              <option key={tier} value={tier}>
                {t(`pleiades.tiers.${tier}` as ParseKeys)}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("pleiades.models.multiplier")} htmlFor="profile-multiplier">
          <input id="profile-multiplier" inputMode="decimal" className={FIELD_CLASS} value={form.multiplier} onChange={set("multiplier")} />
        </Field>
      </div>
      <fieldset className="flex flex-wrap gap-4">
        <legend className="text-xs font-medium text-muted-foreground">{t("pleiades.models.capabilities")}</legend>
        {catalog.capabilities.map((capability) => (
          <label key={capability} className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={form.capabilities[capability] === true}
              onChange={(event) =>
                setForm((c) => ({ ...c, capabilities: { ...c.capabilities, [capability]: event.target.checked } }))
              }
            />
            {t(`pleiades.capability.${capability}` as ParseKeys, { defaultValue: capability })}
          </label>
        ))}
      </fieldset>
      <fieldset className="flex flex-wrap gap-3">
        <legend className="text-xs font-medium text-muted-foreground">{t("pleiades.models.llamacppOptions")}</legend>
        <Field label={t("pleiades.models.llamacppBuild")} htmlFor="profile-llamacpp-build">
          <select id="profile-llamacpp-build" className={FIELD_CLASS} value={form.llamacpp_build} onChange={set("llamacpp_build")}>
            <option value="">{t("pleiades.models.llamacppBuildOfficial")}</option>
            {(llamacpp?.builds ?? []).map((build) => (
              <option key={build} value={build}>
                {build}
              </option>
            ))}
          </select>
        </Field>
        {Object.entries(llamacpp?.options ?? {}).map(([key, spec]) => {
          const id = `profile-llamacpp-${key}`;
          const value = form.llamacpp_options[key] ?? "";
          const setOption = (next: string) =>
            setForm((c) => ({ ...c, llamacpp_options: { ...c.llamacpp_options, [key]: next } }));
          const choices = spec.type === "bool" ? ["true", "false"] : spec.type === "enum" ? spec.values : null;
          return (
            <Field key={key} label={key} htmlFor={id}>
              {choices ? (
                <select id={id} className={FIELD_CLASS} value={value} onChange={(event) => setOption(event.target.value)}>
                  <option value="">{t("pleiades.models.llamacppDefault")}</option>
                  {choices.map((choice) => (
                    <option key={choice} value={choice}>
                      {spec.type === "bool" ? t(choice === "true" ? "pleiades.models.llamacppYes" : "pleiades.models.llamacppNo") : choice}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  id={id}
                  inputMode="decimal"
                  className={FIELD_CLASS}
                  value={value}
                  placeholder={spec.type === "int" || spec.type === "float" ? t("pleiades.models.llamacppRange", { min: spec.min, max: spec.max }) : undefined}
                  onChange={(event) => setOption(event.target.value)}
                />
              )}
            </Field>
          );
        })}
      </fieldset>
      {invalid && (
        <p role="alert" className="text-sm text-destructive">
          {t("pleiades.models.invalidProfile")}
        </p>
      )}
      <ErrorNote error={change.error} />
      <div className="flex gap-2">
        <Button type="submit" disabled={change.isPending}>
          {t("pleiades.common.save")}
        </Button>
        <Button type="button" variant="outline" onClick={onClose}>
          {t("pleiades.common.cancel")}
        </Button>
      </div>
    </form>
  );
}

function StateEditor({ entry, states }: { entry: CatalogModel; states: string[] }) {
  const { t } = useTranslation();
  const change = usePleiadesChange();
  const [state, setState] = useState(entry.state);
  const [reason, setReason] = useState(entry.reason ?? "");
  const needsReason = REASON_STATES.has(state);
  const dirty = state !== entry.state || (needsReason && reason !== (entry.reason ?? ""));
  const id = `state-${entry.model}`;
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-center gap-2">
        <select
          id={id}
          aria-label={t("pleiades.models.stateOf", { model: entry.model })}
          className={`${FIELD_CLASS} w-44`}
          value={state}
          onChange={(event) => setState(event.target.value)}
        >
          {states.map((s) => (
            <option key={s} value={s}>
              {t(`pleiades.modelState.${s}` as ParseKeys, { defaultValue: s })}
            </option>
          ))}
        </select>
        <Button
          size="sm"
          disabled={!dirty || change.isPending || (needsReason && reason.trim() === "")}
          aria-label={t("pleiades.models.applyState", { model: entry.model })}
          onClick={() =>
            change.mutate({
              method: "PUT",
              path: "/pleiades/admin/models/state",
              body: { model: entry.model, state, reason: needsReason ? reason.trim() : null },
            })
          }
        >
          {t("pleiades.common.apply")}
        </Button>
      </div>
      {needsReason && (
        <input
          aria-label={t("pleiades.models.reasonOf", { model: entry.model })}
          placeholder={t("pleiades.models.reason")}
          className={FIELD_CLASS}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
        />
      )}
      {change.error instanceof PleiadesApiError && change.error.code === "vram_required" ? (
        <Alert variant="destructive" role="alert">
          <AlertDescription>{t("pleiades.models.vramRequired", { model: entry.model })}</AlertDescription>
        </Alert>
      ) : (
        <ErrorNote error={change.error} />
      )}
    </div>
  );
}

function RequestsTable() {
  const { t } = useTranslation();
  const number = useNumberFormat();
  const formatDate = useDateFormat();
  const requests = usePleiadesQuery<ModelRequests>("/pleiades/admin/model-requests");
  return (
    <Section id="models-requests" title={t("pleiades.models.requestsTitle")}>
      <QueryBoundary query={requests}>
        {(data) =>
          data.requests.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t("pleiades.models.requestsEmpty")}</p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{t("pleiades.common.model")}</TableHead>
                  <TableHead>{t("pleiades.models.requestOwner")}</TableHead>
                  <TableHead>{t("pleiades.models.requestWorker")}</TableHead>
                  <TableHead>{t("pleiades.models.requestVram")}</TableHead>
                  <TableHead>{t("pleiades.models.requestCreated")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.requests.map((request) => (
                  <TableRow key={`${request.model}/${request.worker_id}`}>
                    <TableCell className="font-medium">{modelLabel(request.model)}</TableCell>
                    <TableCell>{request.owner_email ?? "-"}</TableCell>
                    <TableCell>{request.worker}</TableCell>
                    <TableCell>
                      {request.provisional_vram_gb === null
                        ? "-"
                        : t("pleiades.models.requestVramValue", { value: number(request.provisional_vram_gb) })}
                    </TableCell>
                    <TableCell>{formatDate(request.created_at)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )
        }
      </QueryBoundary>
    </Section>
  );
}

function WorkerLinks({ workers }: { workers: readonly LinkedWorker[] }) {
  const { t } = useTranslation();
  if (workers.length === 0) return <>{t("pleiades.models.noFit")}</>;
  return (
    <>
      {workers.map((worker, index) => (
        <span key={worker.id}>
          {index > 0 && ", "}
          <Link href={workerHref(worker.id)} className="underline">
            {worker.name}
          </Link>
        </span>
      ))}
    </>
  );
}

function MeasurementCell({ benchmarks, model }: { benchmarks: readonly Benchmark[]; model: string }) {
  const { t } = useTranslation();
  const number = useNumberFormat();
  const summary = measurementSummary(benchmarks, model);
  if (summary.count === 0) return <>{t("pleiades.models.noMeasurements")}</>;
  return (
    <div className="flex flex-col gap-1">
      <span>{t("pleiades.models.measurementCount", { count: summary.count })}</span>
      {summary.best && (
        <span>
          {t("pleiades.models.measurementBest", { value: number(summary.best.tokens_per_second) })}{" "}
          <Link href={workerHref(summary.best.worker_id, { tab: "measurements" })} className="underline">
            {summary.best.worker_name}
          </Link>
        </span>
      )}
    </div>
  );
}

function CatalogTable({ catalog, benchmarks }: { catalog: Catalog; benchmarks: readonly Benchmark[] }) {
  const { t } = useTranslation();
  const number = useNumberFormat();
  const change = usePleiadesChange();
  const [editing, setEditing] = useState<ProfileForm | null>(null);
  return (
    <>
      <div>
        <Button variant="outline" onClick={() => setEditing(emptyForm(""))}>
          {t("pleiades.models.newProfile")}
        </Button>
      </div>
      {editing && (
        <ProfileEditor key={editing.model} catalog={catalog} initial={editing} onClose={() => setEditing(null)} />
      )}
      <ErrorNote error={change.error} />
      {catalog.models.length === 0 && <p className="text-sm text-muted-foreground">{t("pleiades.models.empty")}</p>}
      {catalog.models.length > 0 && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{t("pleiades.common.model")}</TableHead>
              <TableHead>{t("pleiades.models.stateAndReason")}</TableHead>
              <TableHead>{t("pleiades.models.profile")}</TableHead>
              <TableHead>{t("pleiades.models.fitWorkers")}</TableHead>
              <TableHead>{t("pleiades.models.installedOn")}</TableHead>
              <TableHead>{t("pleiades.models.measurements")}</TableHead>
              <TableHead>{t("pleiades.common.actions")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {catalog.models.map((entry) => {
              const profile = entry.profile;
              return (
                <TableRow key={entry.model}>
                  <TableCell className="align-top">
                    <div className="font-medium">{modelLabel(entry.model)}</div>
                    <StateBadge group="modelState" state={entry.state} />
                    {entry.reason && <div className="mt-1 text-xs text-muted-foreground">{entry.reason}</div>}
                  </TableCell>
                  <TableCell className="align-top">
                    <StateEditor key={`${entry.state}/${entry.reason}`} entry={entry} states={catalog.states} />
                  </TableCell>
                  <TableCell className="align-top text-xs">
                    {profile ? (
                      <>
                        {profile.provisional && <div className="font-medium">{t("pleiades.models.provisional")}</div>}
                        <div>{[profile.family, profile.size_b ? `${number(profile.size_b)}B` : null, profile.quantization].filter(Boolean).join(" · ") || "-"}</div>
                        <div>{t("pleiades.models.tierValue", { tier: t(`pleiades.tiers.${profile.tier}` as ParseKeys) })}</div>
                        <div>{t("pleiades.models.multiplierValue", { value: number(profile.multiplier) })}</div>
                        <div>
                          {Object.entries(profile.capabilities)
                            .filter(([, on]) => on)
                            .map(([name]) => t(`pleiades.capability.${name}` as ParseKeys, { defaultValue: name }))
                            .join(", ") || "-"}
                        </div>
                      </>
                    ) : (
                      t("pleiades.models.noProfile")
                    )}
                  </TableCell>
                  <TableCell className="align-top text-xs">
                    {catalog.runtimes.map((runtime) => {
                      const workers = entry.fit_workers[runtime] ?? [];
                      const need = requiredVram(profile, runtime);
                      if (need === null) return null;
                      return (
                        <div key={runtime}>
                          {t("pleiades.models.fitLine", { runtime, need: number(need) })} <WorkerLinks workers={workers} />
                        </div>
                      );
                    })}
                  </TableCell>
                  <TableCell className="align-top text-xs" data-testid="installed-on">
                    <WorkerLinks workers={uniqueWorkers([entry.announced_by.map((w) => ({ id: w.worker_id, name: w.worker }))])} />
                  </TableCell>
                  <TableCell className="align-top text-xs" data-testid="measurement-summary">
                    <MeasurementCell benchmarks={benchmarks} model={entry.model} />
                  </TableCell>
                  <TableCell className="align-top">
                    <div className="flex flex-col gap-1">
                      <Button
                        size="sm"
                        variant="outline"
                        aria-label={t("pleiades.models.editProfile", { model: entry.model })}
                        onClick={() => setEditing(formFromProfile(entry.model, profile, catalog.runtimes))}
                      >
                        {t("pleiades.common.edit")}
                      </Button>
                      {profile && (
                        <Button
                          size="sm"
                          variant="destructive"
                          aria-label={t("pleiades.models.deleteProfile", { model: entry.model })}
                          onClick={() =>
                            change.mutate({
                              method: "DELETE",
                              path: `/pleiades/admin/models/profile?model=${encodeURIComponent(entry.model)}`,
                            })
                          }
                        >
                          {t("pleiades.common.delete")}
                        </Button>
                      )}
                    </div>
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      )}
    </>
  );
}

export default function ModelsScreen() {
  const { t } = useTranslation();
  const catalog = usePleiadesQuery<Catalog>("/pleiades/admin/models");
  const benchmarks = usePleiadesQuery<{ benchmarks: Benchmark[] }>("/pleiades/admin/benchmarks");
  return (
    <>
      <RequestsTable />
      <Section id="models-catalog" title={t("pleiades.models.catalog")}>
        <QueryBoundary query={catalog}>{(data) => <CatalogTable catalog={data} benchmarks={benchmarks.data?.benchmarks ?? []} />}</QueryBoundary>
      </Section>
    </>
  );
}
