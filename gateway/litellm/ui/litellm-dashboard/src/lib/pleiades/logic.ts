import { uiHref } from "@/utils/uiHref";
import type { WorkerListRow } from "@/components/pleiades/workerListSelectors";
import type {
  AllocationWorker,
  Benchmark,
  ChartRange,
  Hardware,
  ModelJobCount,
  OverviewAlert,
  OverviewRange,
  Profile,
  QuotaSort,
  QuotaUser,
  SortOrder,
  UsageDay,
  WindowName,
  Worker,
  WindowUse,
} from "./types";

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

// -- Quotas page and User_Detail (usage over time) --

export const CHART_RANGES: readonly ChartRange[] = [7, 30, 90];
export const DEFAULT_CHART_RANGE: ChartRange = 7;
export const MIN_DAYS = 1;
export const MAX_DAYS = 90;
export const DEFAULT_PAGE_SIZE = 25;
export const MAX_PAGE_SIZE = 100;
export const PAGE_SIZES: readonly number[] = [25, 50, 100];
export const QUOTA_WINDOWS: readonly WindowName[] = ["5h", "week", "month"];
export const TOP_USERS = 10;
export const USED_SORT: Record<WindowName, QuotaSort> = { "5h": "used_5h", week: "used_week", month: "used_month" };
/** The Gateway keeps at most this many audit events in the User_Detail. */
export const USER_AUDIT_LIMIT = 20;

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export const isUserId = (value: string | null | undefined): value is string => !!value && UUID_PATTERN.test(value.trim());

export const clampDays = (days: number): number =>
  Number.isFinite(days) ? Math.min(MAX_DAYS, Math.max(MIN_DAYS, Math.trunc(days))) : DEFAULT_CHART_RANGE;
export const clampPageSize = (size: number): number =>
  Number.isFinite(size) ? Math.min(MAX_PAGE_SIZE, Math.max(1, Math.trunc(size))) : DEFAULT_PAGE_SIZE;
export const pageCount = (total: number, pageSize: number): number => Math.max(1, Math.ceil(total / clampPageSize(pageSize)));

export interface QuotaListParams {
  search: string;
  sort: QuotaSort;
  order: SortOrder;
  page: number;
  pageSize: number;
}
export const DEFAULT_LIST_PARAMS: QuotaListParams = {
  search: "",
  sort: "name",
  order: "asc",
  page: 1,
  pageSize: DEFAULT_PAGE_SIZE,
};

export const quotasPath = (params: QuotaListParams): string => {
  const query = new URLSearchParams();
  if (params.search.trim()) query.set("search", params.search.trim());
  query.set("sort", params.sort);
  query.set("order", params.order);
  query.set("page", String(Math.max(1, Math.trunc(params.page))));
  query.set("page_size", String(clampPageSize(params.pageSize)));
  return `/pleiades/admin/quotas?${query.toString()}`;
};

export type UsageKind = "summary" | "series" | "by-model" | "top";
export const usagePath = (kind: UsageKind, days: number, userId?: string | null): string => {
  const query = new URLSearchParams({ days: String(clampDays(days)) });
  if (userId) query.set("user_id", userId);
  return `/pleiades/admin/usage/${kind}?${query.toString()}`;
};

export const usageExportPath = (days: number, params: Pick<QuotaListParams, "search" | "sort" | "order">): string => {
  const query = new URLSearchParams({ days: String(clampDays(days)), sort: params.sort, order: params.order });
  if (params.search.trim()) query.set("search", params.search.trim());
  return `/pleiades/admin/usage/export?${query.toString()}`;
};
export const usageExportFilename = (days: number): string => `usage-${clampDays(days)}d.csv`;

export const userQuotaPath = (userId: string): string => `/pleiades/admin/quotas/${encodeURIComponent(userId)}`;
export const userDetailHref = (userId: string): string => `?user=${encodeURIComponent(userId)}`;

// A text cell that starts with one of these is read as a formula by a spreadsheet. Same rule as the Gateway export.
const FORMULA_PREFIXES = ["=", "+", "-", "@", "\t", "\r"];
export const csvEscape = (cell: string | null | undefined): string => {
  let text = cell === null || cell === undefined ? "" : String(cell);
  if (FORMULA_PREFIXES.some((prefix) => text.startsWith(prefix))) text = `'${text}`;
  if (/[",\r\n]/.test(text)) text = `"${text.replaceAll('"', '""')}"`;
  return text;
};

/** The name, else the e-mail label, else ``null`` (an unknown user: usage rows and no identity record). */
export const userLabel = (user: { name: string | null; email: string | null }): string | null =>
  user.name?.trim() || user.email?.trim() || null;

export const exceededWindows = (user: Pick<QuotaUser, "windows">): WindowName[] =>
  QUOTA_WINDOWS.filter((window) => user.windows[window]?.exceeded);
export const isOverLimit = (user: Pick<QuotaUser, "windows">): boolean => exceededWindows(user).length > 0;

/** A day of the Usage_Series (``YYYY-MM-DD``, a day of the Gateway time zone) shown with ``Intl``, without a time-zone shift. */
export const formatDay = (day: string, locale: string): string => {
  const date = new Date(`${day}T00:00:00Z`);
  return Number.isNaN(date.getTime()) ? day : new Intl.DateTimeFormat(locale, { dateStyle: "short", timeZone: "UTC" }).format(date);
};

/** Bar heights in percent of the tallest day, for the daily chart. A day with no usage is 0. */
export const barHeights = (series: readonly UsageDay[]): number[] => {
  const max = series.reduce((top, day) => Math.max(top, day.weighted_tokens), 0);
  return series.map((day) => (max <= 0 ? 0 : Math.max(day.weighted_tokens > 0 ? 2 : 0, Math.round((day.weighted_tokens / max) * 100))));
};

/** Share of ``value`` in ``total`` as a whole percent between 0 and 100. */
export const sharePercent = (value: number, total: number): number =>
  total <= 0 ? 0 : Math.min(100, Math.max(0, Math.round((value / total) * 100)));

/** The next sort state when the admin selects a column: a new column starts ascending, the same one flips. */
export const nextSort = (current: Pick<QuotaListParams, "sort" | "order">, column: QuotaSort): Pick<QuotaListParams, "sort" | "order"> =>
  current.sort === column ? { sort: column, order: current.order === "asc" ? "desc" : "asc" } : { sort: column, order: "asc" };
export const OVERVIEW_RANGES: readonly OverviewRange[] = ["24h", "7d", "30d"];
export const DEFAULT_OVERVIEW_RANGE: OverviewRange = "24h";
export const overviewPath = (range: OverviewRange): string => `/pleiades/admin/overview?range=${range}`;
export const MAX_ALERTS = 10;
export const PAUSE_DURATIONS = [1800, 3600, 7200, 14400, 28800] as const;
export const WORKER_TABS = ["models", "measurements", "activity", "settings"] as const;
export type WorkerTab = (typeof WORKER_TABS)[number];

export const FLEET_PAGE = "pleiades-fleet";
export const CLUSTER_PAGE = "pleiades-cluster";

export interface WorkerLinkOptions {
  tab?: WorkerTab;
  add?: boolean;
}

export const workerHref = (workerId: string, options: WorkerLinkOptions = {}): string => {
  const params = new URLSearchParams({ worker: workerId });
  if (options.tab) params.set("tab", options.tab);
  if (options.add) params.set("add", "1");
  return `${uiHref(FLEET_PAGE)}?${params.toString()}`;
};

export const fleetHref = (params: Record<string, string> = {}): string => {
  const query = new URLSearchParams(params).toString();
  return query ? `${uiHref(FLEET_PAGE)}?${query}` : uiHref(FLEET_PAGE);
};

export const clusterJobsHref = (): string => `${uiHref(CLUSTER_PAGE)}?jobs=true#cluster-jobs`;

export const alertHref = (alert: OverviewAlert): string | null => {
  if (!alert.worker_id) return alert.kind === "job_queued" ? clusterJobsHref() : null;
  switch (alert.kind) {
    case "too_large":
      return workerHref(alert.worker_id, { tab: "models" });
    case "operation_failed":
      return workerHref(alert.worker_id, { tab: "activity" });
    default:
      return workerHref(alert.worker_id);
  }
};

export const SEVERITY_ORDER: Record<string, number> = { critical: 0, warning: 1, info: 2 };

export const visibleAlerts = (alerts: readonly OverviewAlert[]): OverviewAlert[] =>
  [...alerts]
    .sort((a, b) => (SEVERITY_ORDER[a.severity] ?? 3) - (SEVERITY_ORDER[b.severity] ?? 3) || Date.parse(b.at) - Date.parse(a.at))
    .slice(0, MAX_ALERTS);

export const ratioPercent = (used: number, total: number): number =>
  total <= 0 ? 0 : Math.min(100, Math.max(0, Math.round((used / total) * 100)));

export const modelBars = (models: readonly ModelJobCount[], others: number, othersLabel: string): { model: string; count: number }[] =>
  others > 0 ? [...models, { model: othersLabel, count: others }] : [...models];

export const vramBars = (entries: readonly { name: string; used_gb: number; usable_gb: number }[]) =>
  entries.map((entry) => ({
    ...entry,
    free_gb: Math.max(0, entry.usable_gb - entry.used_gb),
  }));

export const isOutdated = (worker: Pick<Worker, "update_state" | "outdated">): boolean => worker.outdated || worker.update_state === "outdated";

export const toWorkerListRow = (worker: Worker): WorkerListRow => ({
  id: worker.id,
  name: worker.name,
  state: worker.state,
  owner_label: worker.owner_user_id ? (worker.owner_email ?? worker.owner_user_id) : null,
  models: worker.models.map((m) => m.model),
  outdated: isOutdated(worker),
  last_heartbeat_at: worker.last_heartbeat_at,
  vram_total_gb: worker.vram.total_gb,
  paused: worker.pause !== null || worker.state === "paused",
});

export const loadedModels = (worker: Pick<Worker, "models">): string[] => [...new Set(worker.models.filter((m) => m.loaded).map((m) => m.model))];

export const chipSplit = <T,>(items: readonly T[], visible: number): { shown: T[]; rest: number } => ({
  shown: items.slice(0, visible),
  rest: Math.max(0, items.length - visible),
});

export const pauseRemaining = (initialSeconds: number, fetchedAt: number, now: number): number =>
  Math.max(0, initialSeconds - Math.floor((now - fetchedAt) / 1000));
export const workerPausePath = (workerId: string): string => `/pleiades/admin/workers/${encodeURIComponent(workerId)}/pause`;
export const workerResumePath = (workerId: string): string => `/pleiades/admin/workers/${encodeURIComponent(workerId)}/resume`;
export interface AlertTitle {
  key: string;
  values: Record<string, string | number>;
  waitSeconds?: number;
}

export const alertTitle = (alert: OverviewAlert): AlertTitle => {
  const worker = alert.worker_name ?? alert.worker_id ?? "";
  const model = alert.model ?? "";
  const detail = alert.detail;
  const base = "pleiades.cluster.alerts.kind";
  switch (alert.kind) {
    case "worker_offline":
      return { key: `${base}.worker_offline`, values: { worker } };
    case "too_large":
      return { key: detail.fit_status === "offloaded" ? `${base}.offloaded` : `${base}.too_large`, values: { worker, model } };
    case "operation_failed":
      if (detail.source !== "update") return { key: `${base}.operation_failed`, values: { worker, model } };
      return { key: detail.state === "rolled_back" ? `${base}.update_rolled_back` : `${base}.update_failed`, values: { worker } };
    case "job_queued":
      return { key: `${base}.job_queued`, values: { model, count: Number(detail.count ?? 0) }, waitSeconds: Number(detail.wait_seconds ?? 0) };
    case "outdated_agent":
      return { key: `${base}.outdated_agent`, values: { worker } };
    case "cert_expiry": {
      const days = Number(detail.days_left ?? 0);
      return days < 0 ? { key: `${base}.cert_expired`, values: {} } : { key: `${base}.cert_expiry`, values: { count: days } };
    }
  }
};
export const workerDisplayState = (worker: Pick<Worker, "state" | "pause">): string => {
  if (worker.state === "revoked") return "revoked";
  return worker.pause ? "paused" : worker.state;
};

export const gpuSummary = (gpus: readonly { name: string }[]): { name: string | null; more: number } => ({
  name: gpus[0]?.name ?? null,
  more: Math.max(0, gpus.length - 1),
});

export const ariaSort = (active: boolean, order: SortOrder): "ascending" | "descending" | "none" => {
  if (!active) return "none";
  return order === "asc" ? "ascending" : "descending";
};