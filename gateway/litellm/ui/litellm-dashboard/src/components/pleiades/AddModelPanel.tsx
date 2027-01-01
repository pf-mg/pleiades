"use client";
import { CircleCheck, CircleX, TriangleAlert, X } from "lucide-react";
import type { ParseKeys } from "i18next";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { usePleiadesChange, usePleiadesQuery, usePreflight } from "@/lib/pleiades/api";
import type { Catalog, Cluster, CuratedModels, ModelOperation, PushOutcome, PushPreflight, WorkerDetail } from "@/lib/pleiades/types";
import {
  allocationPath,
  bytesToGigabytes,
  canInstall,
  checkReference,
  checkRevision,
  findOperation,
  isHuggingFaceReference,
  AUTO_RUNTIME,
  initialAllocation,
  modelSuggestions,
  needsConfirmation,
  overrideBody,
  pushPath,
  revisionBody,
  type SuggestionSource,
} from "@/lib/pleiades/workerDetailLogic";
import FitStatusBadge from "./FitStatusBadge";
import { FIELD_CLASS } from "./PleiadesShared";
import PushBanner from "./PushBanner";
import { usePanelFormats } from "./usePanelFormats";
import WorkerErrorNote, { CodeNote } from "./WorkerErrorNote";

const DEBOUNCE_MS = 300;
const MODES = ["install", "allocate"] as const;
type Mode = (typeof MODES)[number];

function useDebounced<T>(value: T, delay: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const id = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(id);
  }, [value, delay]);
  return debounced;
}

function Picker({ text, onText, sources }: { text: string; onText: (value: string) => void; sources: Record<SuggestionSource, readonly string[]> }) {
  const { t } = useTranslation();
  const suggestions = modelSuggestions(text, sources);
  return (
    <div className="flex flex-col gap-2">
      <label htmlFor="add-model-input" className="text-xs font-medium text-muted-foreground">
        {t("pleiades.detail.add.modelLabel")}
      </label>
      <input
        id="add-model-input"
        className={FIELD_CLASS}
        value={text}
        autoComplete="off"
        spellCheck={false}
        placeholder={t("pleiades.detail.add.modelPlaceholder")}
        onChange={(event) => onText(event.target.value)}
      />
      {suggestions.length > 0 && (
        <ul className="flex flex-wrap gap-2" aria-label={t("pleiades.detail.add.suggestions")}>
          {suggestions.map((suggestion) => (
            <li key={suggestion.model}>
              <button type="button" className="flex items-center gap-2 rounded border border-border px-2 py-1 text-xs hover:bg-muted" onClick={() => onText(suggestion.model)}>
                <span className="font-medium">{suggestion.model}</span>
                <span className="text-muted-foreground">{suggestion.sources.map((source) => t(`pleiades.detail.add.source.${source}`)).join(", ")}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function RevisionField({ value, onChange, check }: { value: string; onChange: (value: string) => void; check: ReturnType<typeof checkRevision> }) {
  const { t } = useTranslation();
  return (
    <div className="flex flex-col gap-2" data-testid="revision-field">
      <label htmlFor="add-model-revision" className="text-xs font-medium text-muted-foreground">
        {t("pleiades.detail.add.revisionLabel")}
      </label>
      <input
        id="add-model-revision"
        className={FIELD_CLASS}
        value={value}
        autoComplete="off"
        spellCheck={false}
        maxLength={64}
        aria-invalid={check === "invalid"}
        aria-describedby="add-model-revision-help"
        placeholder={t("pleiades.detail.add.revisionPlaceholder")}
        onChange={(event) => onChange(event.target.value)}
      />
      <p id="add-model-revision-help" className="text-xs text-muted-foreground">
        {t("pleiades.detail.add.revisionHelp")}
      </p>
      {check === "invalid" && <CodeNote code="invalid_revision" details={{}} />}
    </div>
  );
}
function Preview({ preflight, revision }: { preflight: PushPreflight; revision?: string }) {
  const { t } = useTranslation();
  const formats = usePanelFormats();
  const warnings = [...new Set([...preflight.warnings, ...preflight.pending_warnings])];
  const gb = (value: number | null) => (value === null ? t("pleiades.detail.unknown") : formats.gigabytes(value));
  return (
    <div className="flex flex-col gap-3 rounded-md border border-border p-3" data-testid="fit-preview">
      <h4 className="text-sm font-medium">{t("pleiades.detail.add.previewTitle")}</h4>
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <div>
          <dt className="text-xs text-muted-foreground">{t("pleiades.detail.add.download")}</dt>
          <dd className="text-sm">{gb(preflight.download_bytes === null ? null : bytesToGigabytes(preflight.download_bytes))}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">{t("pleiades.detail.add.vramNeeded")}</dt>
          <dd className="text-sm">
            {gb(preflight.vram.gb)} <span className="text-xs text-muted-foreground">({t(`pleiades.detail.add.vramSource.${preflight.vram.source}`)})</span>
          </dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">{t("pleiades.detail.add.vramUsable")}</dt>
          <dd className="text-sm">{gb(preflight.usable_gb)}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">{t("pleiades.detail.add.fit")}</dt>
          <dd className="text-sm">
            <FitStatusBadge status={preflight.fit_status} />
          </dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">{t("pleiades.detail.diskFree")}</dt>
          <dd className="text-sm">{gb(preflight.disk_free_bytes === null ? null : bytesToGigabytes(preflight.disk_free_bytes))}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">{t("pleiades.detail.add.reserve")}</dt>
          <dd className="text-sm">{gb(bytesToGigabytes(preflight.storage_reserve_bytes))}</dd>
        </div>
      </dl>
      {warnings.length > 0 && (
        <ul className="flex flex-col gap-1" data-testid="fit-warnings">
          {warnings.map((code) => (
            <li key={code} className="flex items-center gap-2 text-sm">
              <TriangleAlert aria-hidden="true" className="size-4" />
              {t(`pleiades.detail.add.warning.${code}` as ParseKeys, { defaultValue: code })}
            </li>
          ))}
        </ul>
      )}
      {revision && preflight.download_bytes !== null && (
        <p className="text-sm" data-testid="resolved-size">
          {t("pleiades.detail.add.resolvedSize", { size: formats.gigabytes(bytesToGigabytes(preflight.download_bytes)), revision: revision.slice(0, 12) })}
        </p>
      )}
      {preflight.already_installed && <p className="text-sm">{t("pleiades.detail.add.alreadyInstalled")}</p>}
    </div>
  );
}

function OverrideStep({ verdict, reference, pending, onConfirm, onBack }: { verdict: PushPreflight; reference: string; pending: boolean; onConfirm: () => void; onBack: () => void }) {
  const { t } = useTranslation();
  const [understood, setUnderstood] = useState(false);
  return (
    <div role="alertdialog" aria-labelledby="override-title" className="flex flex-col gap-3 rounded-md border border-destructive p-3" data-testid="override-step">
      <h4 id="override-title" className="flex items-center gap-2 text-sm font-semibold">
        <TriangleAlert aria-hidden="true" className="size-4" />
        {t("pleiades.detail.add.overrideTitle")}
      </h4>
      <p className="text-sm">{t("pleiades.detail.add.overrideText", { model: reference })}</p>
      <ul className="list-disc pl-5 text-sm">
        {verdict.pending_warnings.map((code) => (
          <li key={code}>{t(`pleiades.detail.add.warning.${code}` as ParseKeys, { defaultValue: code })}</li>
        ))}
      </ul>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={understood} onChange={(event) => setUnderstood(event.target.checked)} />
        {t("pleiades.detail.add.overrideUnderstand")}
      </label>
      <div className="flex gap-2">
        <Button disabled={!understood || pending} onClick={onConfirm}>
          {t("pleiades.detail.add.overrideConfirm")}
        </Button>
        <Button variant="outline" onClick={onBack}>
          {t("pleiades.detail.add.overrideBack")}
        </Button>
      </div>
    </div>
  );
}

function Result({ operation }: { operation: ModelOperation }) {
  const { t } = useTranslation();
  const finished = operation.state === "completed" || operation.state === "failed" || operation.state === "cancelled" || operation.state === "preflight_refused";
  if (!finished) return null;
  const ok = operation.state === "completed";
  return (
    <div className="flex flex-col gap-2" data-testid="push-result">
      <span className="inline-flex items-center gap-2 text-sm font-medium">
        {ok ? <CircleCheck aria-hidden="true" className="size-4" /> : <CircleX aria-hidden="true" className="size-4" />}
        {t(`pleiades.opState.${operation.state}`, { model: operation.model })}
      </span>
      {operation.result_code && <CodeNote code={operation.result_code} details={{ model: operation.model }} />}
    </div>
  );
}

interface Props {
  workerId: string;
  detail: WorkerDetail;
  runtimes: string[];
  catalog: Catalog | undefined;
  onClose: () => void;
}

export default function AddModelPanel({ workerId, detail, catalog, onClose }: Props) {
  const { t } = useTranslation();
  const cluster = usePleiadesQuery<Cluster>("/pleiades/admin/cluster");
  const curated = usePleiadesQuery<CuratedModels>("/pleiades/admin/curated-models");
  const push = usePleiadesChange<PushOutcome>();
  const allocate = usePleiadesChange();
  const [text, setText] = useState("");
  const [revisionText, setRevisionText] = useState("");
  const [mode, setMode] = useState<Mode>("install");
  const [confirming, setConfirming] = useState(false);
  const [operationId, setOperationId] = useState<number | null>(null);
  const reference = text.trim();
  const debounced = useDebounced(reference, DEBOUNCE_MS);
  const check = checkReference(reference);
  const revisionCheck = checkRevision(reference, revisionText.trim());
  const revision = revisionBody(reference, revisionText);
  const debouncedRevision = useDebounced(revision, DEBOUNCE_MS);
  const needsRevision = isHuggingFaceReference(reference);
  const revisionReady = revisionCheck === "not_needed" || revisionCheck === "valid";
  const settled = debounced === reference && debouncedRevision === revision && checkReference(debounced) === "valid" && revisionReady;
  const preflight = usePreflight(workerId, debounced, settled && operationId === null, debouncedRevision);
  const sources: Record<SuggestionSource, readonly string[]> = {
    catalog: catalog?.models.map((entry) => entry.model) ?? [],
    cluster: [...new Set((cluster.data?.workers ?? []).flatMap((worker) => worker.models.map((model) => model.model)))],
    curated: curated.data?.models ?? [],
  };
  const verdict = settled ? preflight.data : undefined;
  const operation = operationId === null ? null : findOperation(detail.operations, operationId);
  const busy = detail.active_push !== null;

  const start = (confirmed: boolean) => {
    if (!verdict) return;
    push.mutate(
      { method: "POST", path: pushPath(workerId), body: { model: reference, override: overrideBody(verdict, confirmed), ...(revision ? { revision } : {}) } },
      {
        onSuccess: (outcome) => {
          setOperationId(outcome.operation?.id ?? null);
          setConfirming(false);
          if (mode !== "allocate") return;
          const current = initialAllocation(detail.models, detail.allocation_runtimes);
          const name = outcome.operation?.model ?? reference;
          if (current.some((entry) => entry.model === name)) return;
          allocate.mutate({ method: "PUT", path: allocationPath(workerId), body: { models: [...current, { model: name, runtime: AUTO_RUNTIME }] } });
        },
      },
    );
  };

  const changeText = (value: string) => {
    setText(value);
    setConfirming(false);
  };

  const onInstall = () => {
    if (!verdict) return;
    if (needsConfirmation(verdict)) {
      setConfirming(true);
      return;
    }
    start(false);
  };

  return (
    <section aria-labelledby="add-model-title" className="flex flex-col gap-4 rounded-lg border border-border p-4" data-testid="add-model-panel">
      <div className="flex items-center justify-between gap-2">
        <h3 id="add-model-title" className="text-base font-semibold">
          {t("pleiades.detail.add.title", { worker: detail.worker.name })}
        </h3>
        <Button size="icon-sm" variant="ghost" aria-label={t("pleiades.detail.add.close")} onClick={onClose}>
          <X aria-hidden="true" />
        </Button>
      </div>
      {operationId === null && (
        <>
          <Picker text={text} onText={changeText} sources={sources} />
          {needsRevision && <RevisionField value={revisionText} onChange={(value) => { setRevisionText(value); setConfirming(false); }} check={revisionCheck} />}
          {check === "invalid" && <CodeNote code="invalid_model_reference" details={{}} />}
          {check === "cloud" && <CodeNote code="cloud_model" details={{ model: reference }} />}
          {check === "valid" && revisionReady && !verdict && (
            <p className="text-sm text-muted-foreground" role="status">
              {preflight.isError ? "" : t("pleiades.detail.add.checking")}
            </p>
          )}
          {check === "valid" && preflight.isError && settled && <WorkerErrorNote error={preflight.error} />}
          {verdict && <Preview preflight={verdict} revision={revision} />}
          {verdict?.verdict === "refused" && verdict.code && <CodeNote code={verdict.code} details={{ ...verdict.details, model: verdict.model, download_bytes: verdict.download_bytes, disk_free_bytes: verdict.disk_free_bytes, storage_reserve_bytes: verdict.storage_reserve_bytes, agent_version: verdict.agent_version }} />}
          {verdict && canInstall(verdict) && !confirming && (
            <fieldset className="flex flex-wrap gap-4">
              <legend className="text-xs font-medium text-muted-foreground">{t("pleiades.detail.add.modeLegend")}</legend>
              {MODES.map((value) => (
                <label key={value} className="flex items-center gap-2 text-sm">
                  <input type="radio" name="add-model-mode" checked={mode === value} onChange={() => setMode(value)} />
                  {t(`pleiades.detail.add.mode.${value}`)}
                </label>
              ))}
            </fieldset>
          )}
          {confirming && verdict && <OverrideStep verdict={verdict} reference={reference} pending={push.isPending} onConfirm={() => start(true)} onBack={() => setConfirming(false)} />}
          {verdict && canInstall(verdict) && !confirming && (
            <div>
              <Button disabled={push.isPending || busy} onClick={onInstall}>
                {t(mode === "allocate" ? "pleiades.detail.add.installAllocate" : "pleiades.detail.add.install")}
              </Button>
            </div>
          )}
          <WorkerErrorNote error={push.error} />
        </>
      )}
      {operationId !== null && (
        <div className="flex flex-col gap-3">
          <PushBanner workerId={workerId} push={detail.active_push} />
          {operation && <Result operation={operation} />}
          {!operation && !detail.active_push && <p className="text-sm text-muted-foreground">{t("pleiades.detail.add.waiting")}</p>}
          <WorkerErrorNote error={allocate.error} />
          <div>
            <Button variant="outline" onClick={onClose}>
              {t("pleiades.detail.add.done")}
            </Button>
          </div>
        </div>
      )}
    </section>
  );
}
