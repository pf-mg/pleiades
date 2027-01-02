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

export type PauseOrigin = "owner" | "admin";
export interface PauseInfo {
  paused_by: PauseOrigin | null;
  started_at: string | null;
  paused_until: string;
  duration_seconds: number | null;
  remaining_seconds: number;
}
export interface ActivePush {
  operation_id: number;
  model: string;
  state: string;
  bytes_done: number | null;
  bytes_total: number | null;
  percent: number | null;
}
export interface WorkerVram {
  total_gb: number;
  used_gb: number;
  usable_gb: number;
}
export type UpdateState = "current" | "outdated" | "updating" | "failed" | "rolled_back" | "disabled";
export interface Worker {
  id: string;
  name: string;
  state: string;
  connected: boolean;
  last_heartbeat_at: string | null;
  hardware: Hardware;
  mode: string;
  owner_user_id: string | null;
  owner_email: string | null;
  sharing: string;
  os: string | null;
  models: WorkerModel[];
  active_jobs: number;
  capacity: number;
  local_usage: LocalUsage;
  agent_version: string | null;
  update_state: UpdateState;
  outdated: boolean;
  installed_models: number | null;
  active_push: ActivePush | null;
  vram: WorkerVram;
  pause: PauseInfo | null;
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
  llamacpp_build?: string | null;
  llamacpp_options?: Record<string, string | number | boolean>;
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

export type OverviewRange = "24h" | "7d" | "30d";
export type AlertKind = "worker_offline" | "too_large" | "operation_failed" | "job_queued" | "outdated_agent" | "cert_expiry";
export type AlertSeverity = "critical" | "warning" | "info";
export interface OverviewAlert {
  kind: AlertKind;
  severity: AlertSeverity;
  at: string;
  worker_id: string | null;
  worker_name: string | null;
  model: string | null;
  detail: Record<string, unknown>;
}
export interface Unavailable {
  available: false;
}
export type Available<T> = ({ available: true } & T) | Unavailable;
export interface OverviewCards {
  workers: Available<{ online: number; total: number; offline: number; timed_paused: number }>;
  vram: Available<{ used_gb: number; usable_gb: number; percent: number | null }>;
  jobs: Available<{ running: number; queued: number }>;
  outdated: Available<{ count: number }>;
  error_rate: Available<{ done: number; failed: number; rate: number | null }>;
}
export interface RequestsPoint {
  t: string;
  local: number;
  upstream: number;
  real_tokens: number;
  weighted_tokens: number;
}
export interface JobTimePoint {
  t: string;
  jobs: number;
  p50_seconds: number | null;
  p95_seconds: number | null;
  queue_p95_seconds: number | null;
}
export interface VramWorkerEntry {
  worker_id: string;
  name: string;
  used_gb: number;
  usable_gb: number;
}
export interface ModelJobCount {
  model: string;
  count: number;
}
export interface OverviewCharts {
  requests_tokens: Available<{
    points: RequestsPoint[];
    totals: { local: number; upstream: number; real_tokens: number; weighted_tokens: number; requests: number };
  }>;
  job_time: Available<{ points: JobTimePoint[]; total_jobs: number }>;
  vram_per_worker: Available<{ workers: VramWorkerEntry[] }>;
  jobs_by_model: Available<{ models: ModelJobCount[]; others: number; total: number }>;
}
export interface Overview {
  range: OverviewRange;
  generated_at: string;
  bucket_seconds: number;
  cards: OverviewCards;
  charts: OverviewCharts;
  alerts: OverviewAlert[];
}
export type UseScope = "owner" | "cluster";

export interface DetailAgent {
  agent_version: string | null;
  update_state: UpdateState;
  outdated: boolean;
  manifest_version: string | null;
  last_attempt: UpdateAttempt | null;
  auto_update_enabled: boolean | null;
}

export interface UpdateAttempt {
  target_version: string;
  state: string;
  result_code: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface DetailHardware extends Hardware {
  disk_free_bytes?: number;
}

export interface DetailWorker {
  id: string;
  name: string;
  state: string;
  connected: boolean;
  mode: string | null;
  os: string | null;
  created_at: string | null;
  last_heartbeat_at: string | null;
  owner_user_id: string | null;
  owner_email: string | null;
  use_scope: UseScope | null;
  hardware: DetailHardware;
  security: Record<string, unknown>;
  disk_free_bytes: number | null;
  vram: WorkerVram;
  agent: DetailAgent;
  pause: PauseInfo | null;
  /** ok, degraded or cooldown. Absent on a Gateway that predates the safety state. */
  safety_state?: string | null;
  safety_updated_at?: string | null;
  active_jobs: number;
  capacity: number;
}

export interface DetailModel {
  model: string;
  installed: boolean;
  allocated: boolean;
  announced: boolean;
  size_bytes: number | null;
  runtime: string | null;
  loaded: boolean | null;
  max_concurrency: number | null;
  fit_status: FitStatus | null;
  fit_reason: string | null;
  required_vram_gb: number | null;
  usable_vram_gb: number | null;
  gpu_residency: number | null;
  fit_checked_at: string | null;
}

export type OperationState = "preflight_refused" | "requested" | "downloading" | "interrupted" | "completed" | "failed" | "cancelled";

export interface ModelOperation {
  id: number;
  worker_id: string;
  kind: "push" | "removal";
  model: string;
  requested_by: string;
  state: OperationState;
  result_code: string | null;
  bytes_done: number | null;
  bytes_total: number | null;
  warnings: string[];
  override: boolean;
  retries: number;
  started_at: string | null;
  finished_at: string | null;
}

export interface WorkerDetail {
  worker: DetailWorker;
  models: DetailModel[];
  installed_known: boolean;
  pending_allocations: { model: string; requested_by: string }[];
  allocation_runtimes?: Record<string, string>;
  active_push: ActivePush | null;
  operations: ModelOperation[];
  update_attempts: UpdateAttempt[];
  jobs: Job[];
  measurements: Benchmark[];
  limits: { operations: number; update_attempts: number; jobs: number; measurements: number };
}

export type PreflightVerdict = "accepted" | "override_required" | "refused";

export interface PushPreflight {
  worker_id: string;
  model: string;
  verdict: PreflightVerdict;
  code: string | null;
  warnings: string[];
  pending_warnings: string[];
  fit_status: string | null;
  download_bytes: number | null;
  vram: { gb: number | null; source: "profile" | "registry" | "measured" | "unknown" };
  usable_gb: number | null;
  has_gpu: boolean;
  disk_free_bytes: number | null;
  storage_reserve_bytes: number;
  registry: string;
  already_installed: boolean;
  catalog_state: string | null;
  agent_version: string | null;
  details: Record<string, unknown>;
}

export interface PushOutcome {
  status: string;
  operation: ModelOperation | null;
}

export interface CuratedModels {
  models: string[];
}

export type BackendKind = "chat" | "ocr" | "speech";
export interface BackendModel {
  model: string;
  max_model_len: number | null;
  state: string | null;
  reason: string | null;
}
export interface BackendInstance {
  id: string;
  backend_id: string;
  kind: BackendKind;
  base_url: string;
  concurrency_limit: number;
  has_api_key: boolean;
  insecure_channel: boolean;
  state: "available" | "unavailable";
  last_probe_at: string | null;
  last_error: string | null;
  in_flight: number;
  breaker_open: boolean;
  models: BackendModel[];
}
export interface Backend {
  id: string;
  name: string;
  created_by: string;
  created_at: string | null;
  instances: BackendInstance[];
}
export interface Backends {
  backends: Backend[];
}
export interface BackendSyncOutcome {
  added: string[];
  removed: string[];
  kept: number;
  error: string | null;
}
export interface BackendInstanceResult {
  instance: BackendInstance;
  sync: BackendSyncOutcome | null;
}
export interface WorkerSafetyEvent {
  id: number;
  kind: string;
  model: string | null;
  detail: Record<string, unknown>;
  created_at: string | null;
}

/** `GET /pleiades/admin/workers/{id}/safety-events`: the latest events, newest first. */
export interface WorkerSafetyEvents {
  worker_id: string;
  events: WorkerSafetyEvent[];
  limit: number;
}

export type ModelAuthorization = "authorized" | "not_authorized";

export interface ModelScopeEntry {
  model: string;
  authorization: ModelAuthorization;
  max_concurrency: number | null;
}

/** A schedule window in UTC: weekday 0 (Monday) to 6 (Sunday), minutes of that day (end 1 to 1440). */
export interface ScheduleWindow {
  weekday: number;
  start_minute: number;
  end_minute: number;
}

/** `GET /pleiades/admin/workers/{id}/scope`: the model authorizations and the schedule. */
export interface WorkerScope {
  worker_id: string;
  models: ModelScopeEntry[];
  schedule: ScheduleWindow[];
}

/** `POST /pleiades/admin/workers/{id}/rotate`. The new token is never in the answer. */
export interface RotateResult {
  worker_id: string;
  rotated: boolean;
  overlap_ends_at: string;
  expires_at: string | null;
}
