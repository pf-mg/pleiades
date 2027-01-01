import type { Benchmark, DetailModel, ModelOperation, PushPreflight } from "./types";

const SEGMENT = "[a-z0-9][a-z0-9._-]*";
const TAG = "[A-Za-z0-9][A-Za-z0-9._-]*";
const REFERENCE = new RegExp(`^(?:${SEGMENT}/)?${SEGMENT}(?::${TAG})?$`);
const CLOUD_SUFFIXES = [":cloud", "-cloud"] as const;

export const MAX_SUGGESTIONS = 8;
export const ACTIVE_OPERATION_STATES: readonly string[] = ["requested", "downloading", "interrupted"];
export const ADD_MODEL_FLAG = "1";

const HF_SEGMENT = "[A-Za-z0-9][A-Za-z0-9._-]*";
const HF_REFERENCE = new RegExp(`^(?:hf\\.co|huggingface\\.co)/${HF_SEGMENT}/${HF_SEGMENT}(?::${TAG})?$`);
const REVISION = /^[0-9a-f]{40}$/i;
/** A Hugging Face GGUF reference: `hf.co/<owner>/<repo>[:<file or quantization>]`. It needs a commit id (revision). */
export const isHuggingFaceReference = (raw: string): boolean => HF_REFERENCE.test(raw) && !raw.includes("..");
export const isValidModelReference = (raw: string): boolean => REFERENCE.test(raw) || isHuggingFaceReference(raw);
export const isValidRevision = (raw: string): boolean => REVISION.test(raw);
export type RevisionCheck = "not_needed" | "empty" | "invalid" | "valid";
/** The commit id only matters for a Hugging Face reference: 40 hexadecimal characters, nothing shorter and no branch name. */
export const checkRevision = (reference: string, revision: string): RevisionCheck => {
  if (!isHuggingFaceReference(reference)) return "not_needed";
  if (revision === "") return "empty";
  return isValidRevision(revision) ? "valid" : "invalid";
};
/** The form the Gateway stores: lower case. `undefined` when the reference is not a Hugging Face one. */
export const revisionBody = (reference: string, revision: string): string | undefined =>
  isHuggingFaceReference(reference) ? revision.trim().toLowerCase() : undefined;

export const isCloudReference = (raw: string): boolean => {
  const lower = raw.toLowerCase();
  return CLOUD_SUFFIXES.some((suffix) => lower.endsWith(suffix));
};

export type ReferenceCheck = "empty" | "invalid" | "cloud" | "valid";

export const checkReference = (raw: string): ReferenceCheck => {
  if (raw === "") return "empty";
  if (!isValidModelReference(raw)) return "invalid";
  return isCloudReference(raw) ? "cloud" : "valid";
};

export type SuggestionSource = "catalog" | "cluster" | "curated";
const SOURCE_ORDER: readonly SuggestionSource[] = ["catalog", "cluster", "curated"];

export interface Suggestion {
  model: string;
  sources: SuggestionSource[];
}

export const modelSuggestions = (query: string, sources: Record<SuggestionSource, readonly string[]>): Suggestion[] => {
  const needle = query.trim().toLowerCase();
  const byModel = new Map<string, Set<SuggestionSource>>();
  for (const source of SOURCE_ORDER) {
    for (const model of sources[source]) {
      if (needle !== "" && !model.toLowerCase().includes(needle)) continue;
      byModel.set(model, (byModel.get(model) ?? new Set()).add(source));
    }
  }
  return [...byModel.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .slice(0, MAX_SUGGESTIONS)
    .map(([model, found]) => ({ model, sources: SOURCE_ORDER.filter((source) => found.has(source)) }));
};

export const bytesPercent = (done: number | null, total: number | null): number | null =>
  done === null || !total || total <= 0 ? null : Math.max(0, Math.min(100, Math.floor((done * 100) / total)));

export const bytesToGigabytes = (bytes: number): number => bytes / 1024 ** 3;

export const needsConfirmation = (preflight: PushPreflight): boolean => preflight.verdict === "override_required";
export const canInstall = (preflight: PushPreflight): boolean =>
  preflight.verdict !== "refused" && !preflight.already_installed;

export const overrideBody = (preflight: PushPreflight, confirmed: boolean): string[] =>
  confirmed ? preflight.pending_warnings : [];

export const typedNameMatches = (typed: string, name: string): boolean => typed === name;

export const findOperation = (operations: readonly ModelOperation[], id: number): ModelOperation | null =>
  operations.find((operation) => operation.id === id) ?? null;

export interface AllocationDraftEntry {
  model: string;
  runtime: string;
}

export const AUTO_RUNTIME = "";
export const initialAllocation = (models: readonly DetailModel[], chosen: Readonly<Record<string, string>> = {}): AllocationDraftEntry[] =>
  models.filter((row) => row.allocated).map((row) => ({ model: row.model, runtime: chosen[row.model] ?? AUTO_RUNTIME }));

export const toggleAllocation = (
  draft: readonly AllocationDraftEntry[],
  model: string,
  on: boolean,
  runtime: string,
): AllocationDraftEntry[] => {
  const rest = draft.filter((entry) => entry.model !== model);
  return on ? [...rest, { model, runtime }] : rest;
};

export const setRuntime = (draft: readonly AllocationDraftEntry[], model: string, runtime: string): AllocationDraftEntry[] =>
  draft.map((entry) => (entry.model === model ? { ...entry, runtime } : entry));

export const allocationChanged = (draft: readonly AllocationDraftEntry[], saved: readonly AllocationDraftEntry[]): boolean => {
  const key = (entries: readonly AllocationDraftEntry[]) => entries.map((e) => `${e.model}\u0000${e.runtime}`).sort().join("\n");
  return key(draft) !== key(saved);
};

export interface MeasurementSummary {
  count: number;
  best: { tokens_per_second: number; worker_id: string; worker_name: string } | null;
}

export const measurementSummary = (benchmarks: readonly Benchmark[], model: string): MeasurementSummary => {
  const rows = benchmarks.filter((row) => row.model === model);
  const ranked = rows
    .filter((row) => row.fits && row.tokens_per_second !== null)
    .sort((a, b) => (b.tokens_per_second ?? 0) - (a.tokens_per_second ?? 0));
  const top = ranked[0];
  return {
    count: rows.length,
    best: top ? { tokens_per_second: top.tokens_per_second ?? 0, worker_id: top.worker_id, worker_name: top.worker_name } : null,
  };
};

export interface LinkedWorker {
  id: string;
  name: string;
}

export const uniqueWorkers = (lists: readonly (readonly LinkedWorker[])[]): LinkedWorker[] => {
  const byId = new Map<string, LinkedWorker>();
  for (const list of lists) for (const worker of list) if (!byId.has(worker.id)) byId.set(worker.id, worker);
  return [...byId.values()].sort((a, b) => a.name.localeCompare(b.name));
};

export const removeModelPath = (workerId: string, model: string): string =>
  `/pleiades/admin/workers/${encodeURIComponent(workerId)}/models/${encodeURIComponent(model)}`;
export const pushPath = (workerId: string): string => `/pleiades/admin/workers/${encodeURIComponent(workerId)}/model-push`;
export const preflightPath = (workerId: string): string => `${pushPath(workerId)}/preflight`;
export const cancelPushPath = (workerId: string, operationId: number): string => `${pushPath(workerId)}/${operationId}/cancel`;
export const allocationPath = (workerId: string): string => `/pleiades/admin/workers/${encodeURIComponent(workerId)}/allocation`;
export const detailPath = (workerId: string): string => `/pleiades/admin/workers/${encodeURIComponent(workerId)}/detail`;
export const benchmarkRequestPath = (workerId: string): string => `/pleiades/admin/workers/${encodeURIComponent(workerId)}/benchmarks`;
export const removeWorkerPath = (workerId: string): string => `/pleiades/admin/workers/${encodeURIComponent(workerId)}`;
