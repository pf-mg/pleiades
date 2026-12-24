export interface Gpu {
  name: string;
  vram_total_gb: number;
  vram_free_gb: number;
}

export interface Hardware {
  gpus?: Gpu[];
  cpu_threads?: number;
  ram_total_gb?: number;
}

export interface WorkerModel {
  model: string;
  runtime: string;
  loaded: boolean;
  max_concurrency: number;
}

export interface LocalUsage {
  requests: number;
  input_tokens: number;
  output_tokens: number;
}

export interface Worker {
  id: string;
  name: string;
  state: string;
  connected: boolean;
  last_heartbeat_at: string | null;
  hardware: Hardware;
  mode: string;
  owner_email: string | null;
  sharing: string;
  os: string | null;
  models: WorkerModel[];
  active_jobs: number;
  capacity: number;
  local_usage: LocalUsage;
}

export interface Upstream {
  name: string;
  model: string;
  provider: string;
  host: string | null;
  max_concurrency: number | null;
}

export interface CertificateHealth {
  expires_at: string;
  days_left: number;
  warn: boolean;
}

export interface Health {
  certificate: CertificateHealth | null;
}

export interface Cluster {
  workers: Worker[];
  upstreams: Upstream[];
}

export interface Job {
  id: string;
  email: string;
  model: string;
  state: string;
  priority: number;
  attempt: number;
  worker_id: string | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  error_code: string | null;
}

export interface Profile {
  model: string;
  family: string | null;
  size_b: number | null;
  quantization: string | null;
  context_window: number | null;
  vram_gb: Record<string, number | Record<string, number>>;
  capabilities: Record<string, boolean>;
  tier: number;
  multiplier: number;
  vllm_args: Record<string, unknown>;
  provisional: boolean;
}

export interface FitWorker {
  id: string;
  name: string;
}

export interface CatalogModel {
  model: string;
  state: string;
  reason: string | null;
  updated_by: string;
  profile: Profile | null;
  fit_workers: Record<string, FitWorker[]>;
  announced_by: { worker_id: string; worker: string; runtime: string; loaded: boolean }[];
}

export interface Catalog {
  models: CatalogModel[];
  states: string[];
  runtimes: string[];
  capabilities: string[];
}

export interface ModelRequest {
  model: string;
  owner_email: string | null;
  worker_id: string;
  worker: string;
  provisional_vram_gb: number | null;
  created_at: string | null;
}

export interface ModelRequests {
  requests: ModelRequest[];
}

export interface Benchmark {
  worker_id: string;
  worker_name: string;
  model: string;
  runtime: string;
  concurrency: number;
  tokens_per_second: number | null;
  ttft_p50_ms: number | null;
  ttft_p95_ms: number | null;
  peak_vram_gb: number | null;
  fits: boolean;
  at: string | null;
}

export type FitStatus = "fits" | "too_large" | "unknown_vram" | "offloaded";

export interface AnnouncedModel {
  model: string;
  runtime: string;
  fit_status: FitStatus | null;
  fit_reason: string | null;
  required_vram_gb: number | null;
  usable_vram_gb: number | null;
  gpu_residency: number | null;
  fit_checked_at: string | null;
}

export interface AllocationWorker {
  worker_id: string;
  name: string;
  state: string;
  owner_email: string | null;
  vram_total_gb: number;
  vram_free_gb: number;
  allocations: { model: string; state: string; requested_by: string }[];
  announced: AnnouncedModel[];
}

export interface Allocations {
  workers: AllocationWorker[];
  runtimes: string[];
}

export interface WindowUse {
  used: number;
  limit: number | null;
  remaining?: number | null;
  exceeded: boolean;
  window_start?: string;
}
export type WindowName = "5h" | "week" | "month";
export type WindowLimits = Record<WindowName, number | null>;
/** Another identity record with the same alias key as the shown user (a possible duplicate account). */
export interface DuplicateRef {
  user_id: string;
  email: string;
}
export type QuotaSort = "name" | "email" | "last_seen" | "used_5h" | "used_week" | "used_month";
export type SortOrder = "asc" | "desc";
export interface QuotaUser {
  user_id: string;
  /** The e-mail is a label only. A user with usage and no identity record has none. */
  email: string | null;
  name: string | null;
  first_seen_at: string | null;
  last_seen_at: string | null;
  windows: Record<WindowName, WindowUse>;
  limits: WindowLimits;
  override: WindowLimits | null;
  duplicates: DuplicateRef[];
}
export interface LocalUsageRow {
  worker_id: string;
  worker_name: string;
  user_id: string;
  email: string | null;
  requests: number;
  input_tokens: number;
  output_tokens: number;
}
export interface Quotas {
  unit: string;
  timezone: string;
  defaults: WindowLimits;
  page: number;
  page_size: number;
  total: number;
  sort: QuotaSort;
  order: SortOrder;
  users: QuotaUser[];
  local_usage: LocalUsageRow[];
}
/** Days of a Chart_Range. The Gateway accepts 1 to 90. */
export type ChartRange = 7 | 30 | 90;
export interface UsageTotals {
  requests: number;
  input_tokens: number;
  output_tokens: number;
  weighted_tokens: number;
}
export interface UsageSummary extends UsageTotals {
  days: number;
  user_id: string | null;
  real_tokens: number;
  active_users: number;
}
export interface UsageDay extends UsageTotals {
  day: string;
  active_users: number;
}
export interface UsageSeries {
  days: number;
  user_id: string | null;
  series: UsageDay[];
}
export interface ModelUsage extends UsageTotals {
  model: string;
}
export interface UsageByModel {
  days: number;
  user_id: string | null;
  models: ModelUsage[];
}
export interface TopUser extends UsageTotals {
  user_id: string;
  email: string | null;
  name: string | null;
}
export interface UsageTop {
  days: number;
  user_id: string | null;
  users: TopUser[];
}
export interface UserIdentity {
  email: string | null;
  name: string | null;
  /** The Rocket_Web role, when the Gateway has one. The identity record does not store it today. */
  role?: string | null;
  first_seen_at: string | null;
  last_seen_at: string | null;
}
/** Key_Metadata as the Gateway last saw it. The Gateway sees a key only when a request uses it. */
export interface KeyMetadata {
  exists: boolean;
  created_at: string | null;
  expires_at: string | null;
  last_used_at: string | null;
}
export interface UserAuditEvent {
  id: number;
  at: string | null;
  actor: string;
  action: string;
  target: string;
  result: string;
  details: Record<string, unknown>;
}
export interface UserDetail {
  user_id: string;
  override: WindowLimits | null;
  defaults: WindowLimits;
  effective: WindowLimits;
  /** False when the user has usage rows or an override and no identity record ("unknown user"). */
  known: boolean;
  identity: UserIdentity | null;
  key: KeyMetadata | null;
  windows: Record<WindowName, WindowUse>;
  limits: WindowLimits;
  in_flight: { count: number; weighted_tokens: number };
  duplicates: DuplicateRef[];
  audit: { available: boolean; records: UserAuditEvent[] };
}
export interface AutoChoices {
  days: number;
  total: number;
  downgraded: number;
  by_tier: { tier: number; count: number }[];
  by_model: { model: string; count: number }[];
  choices: { tier: number; model: string; downgraded: boolean; count: number }[];
}

export interface IpEntry {
  id: number;
  cidr: string;
  description: string;
  created_by: string;
  created_at: string | null;
}

export interface IpList {
  entries: IpEntry[];
  using_bootstrap: boolean;
  bootstrap_ranges: string[];
  client_ip: string;
}

export interface AuditRecord {
  id: number;
  at: string;
  actor: string;
  action: string;
  target: string;
  origin_ip: string;
  result: string;
  details: Record<string, unknown>;
}

export interface AuditPage {
  available: boolean;
  records: AuditRecord[];
}
