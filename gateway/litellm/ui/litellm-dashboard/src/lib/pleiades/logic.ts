import type { AllocationWorker, Benchmark, Hardware, Profile, WindowUse } from "./types";

export const CONCURRENCY_LEVELS = [1, 4, 16] as const;

export const vramSummary = (hardware: Hardware): { total: number; free: number } =>
  (hardware.gpus ?? []).reduce(
    (sum, gpu) => ({ total: sum.total + gpu.vram_total_gb, free: sum.free + gpu.vram_free_gb }),
    { total: 0, free: 0 },
  );

export const loadPercent = (active: number, capacity: number): number =>
  capacity <= 0 ? 0 : Math.min(100, Math.round((active / capacity) * 100));

export const usagePercent = (window: WindowUse): number | null =>
  window.limit === null || window.limit <= 0 ? null : Math.min(100, Math.round((window.used / window.limit) * 100));

export interface BenchmarkRow {
  key: string;
  worker: string;
  runtime: string;
  levels: Map<number, Benchmark>;
}

export interface BenchmarkGroup {
  model: string;
  rows: BenchmarkRow[];
  levels: number[];
}

export const groupBenchmarks = (benchmarks: readonly Benchmark[]): BenchmarkGroup[] => {
  const byModel = new Map<string, Map<string, BenchmarkRow>>();
  for (const b of benchmarks) {
    const rows = byModel.get(b.model) ?? new Map<string, BenchmarkRow>();
    const key = `${b.worker_id}/${b.runtime}`;
    const row = rows.get(key) ?? { key, worker: b.worker_name, runtime: b.runtime, levels: new Map() };
    row.levels.set(b.concurrency, b);
    rows.set(key, row);
    byModel.set(b.model, rows);
  }
  return [...byModel.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([model, rows]) => {
      const list = [...rows.values()].sort((a, b) => a.worker.localeCompare(b.worker));
      const seen = new Set<number>();
      list.forEach((row) => row.levels.forEach((_, level) => seen.add(level)));
      return { model, rows: list, levels: [...seen].sort((a, b) => a - b) };
    });
};

export const fastestWorker = (group: BenchmarkGroup, level: number): string | null => {
  const ranked = group.rows
    .map((row) => ({ row, b: row.levels.get(level) }))
    .filter((entry): entry is { row: BenchmarkRow; b: Benchmark } => !!entry.b && entry.b.fits)
    .filter((entry) => entry.b.tokens_per_second !== null)
    .sort((a, b) => (b.b.tokens_per_second ?? 0) - (a.b.tokens_per_second ?? 0));
  return ranked.length > 1 ? ranked[0].row.key : null;
};

export interface AllocationDraftItem {
  model: string;
  runtime: string;
}

export const allocationDraft = (worker: AllocationWorker, defaultRuntime: string): AllocationDraftItem[] => {
  const runtimeOf = new Map(worker.announced.map((m) => [m.model, m.runtime]));
  return worker.allocations.map((a) => ({ model: a.model, runtime: runtimeOf.get(a.model) ?? defaultRuntime }));
};

export const requiredVram = (profile: Profile | null, runtime: string): number | null => {
  const value = profile?.vram_gb[runtime];
  if (typeof value === "number") return value;
  if (value && typeof value === "object") {
    const byQuantization = value[profile?.quantization ?? ""];
    return typeof byQuantization === "number" ? byQuantization : null;
  }
  return null;
};

export const parseLimit = (raw: string): number | null | "invalid" => {
  const trimmed = raw.trim();
  if (trimmed === "") return null;
  const value = Number(trimmed);
  return Number.isFinite(value) && value >= 0 ? value : "invalid";
};

export const parseOptionalNumber = (raw: string): number | null | "invalid" => parseLimit(raw);

export const toRegistrationTtl = (hours: number): number => Math.round(hours * 3600);

export const isoFromLocalInput = (value: string): string | undefined =>
  value ? new Date(value).toISOString() : undefined;

export const auditQuery = (filters: { actor: string; action: string; since: string; until: string }): string => {
  const params = new URLSearchParams();
  if (filters.actor.trim()) params.set("actor", filters.actor.trim());
  if (filters.action.trim()) params.set("action", filters.action.trim());
  const since = isoFromLocalInput(filters.since);
  const until = isoFromLocalInput(filters.until);
  if (since) params.set("since", since);
  if (until) params.set("until", until);
  params.set("limit", "200");
  return `/pleiades/admin/audit?${params.toString()}`;
};
