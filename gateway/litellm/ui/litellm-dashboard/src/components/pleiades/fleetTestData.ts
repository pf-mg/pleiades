import type { Cluster, DetailModel, DetailWorker, Overview, PushPreflight, Worker, WorkerDetail } from "@/lib/pleiades/types";

const GPU = (free: number, total = 24) => ({ name: "RTX 4090", vram_total_gb: total, vram_free_gb: free });

export const worker = (overrides: Partial<Worker> & Pick<Worker, "id" | "name">): Worker => ({
  state: "online",
  connected: true,
  last_heartbeat_at: "2030-01-02T03:04:05Z",
  hardware: { gpus: [GPU(20)], cpu_threads: 16, ram_total_gb: 64 },
  mode: "cluster",
  owner_user_id: null,
  owner_email: null,
  sharing: "shared",
  os: "linux",
  models: [],
  active_jobs: 0,
  capacity: 4,
  local_usage: { requests: 0, input_tokens: 0, output_tokens: 0 },
  agent_version: "1.2.0",
  update_state: "current",
  outdated: false,
  installed_models: 0,
  active_push: null,
  vram: { total_gb: 24, used_gb: 4, usable_gb: 24 },
  pause: null,
  ...overrides,
});

export const GPU_BOX = worker({
  id: "w1",
  name: "gpu-box",
  hardware: { gpus: [GPU(20), GPU(10)], cpu_threads: 16, ram_total_gb: 64 },
  models: [
    { model: "llama-70b", runtime: "vllm", loaded: true, max_concurrency: 4 },
    { model: "qwen3", runtime: "ollama", loaded: false, max_concurrency: 2 },
  ],
  vram: { total_gb: 48, used_gb: 14, usable_gb: 48 },
});

export const ANA_LAPTOP = worker({
  id: "w2",
  name: "ana-laptop",
  state: "offline",
  connected: false,
  last_heartbeat_at: null,
  mode: "personal",
  owner_user_id: "11111111-1111-4111-8111-111111111111",
  owner_email: "ana@example.com",
  sharing: "private",
  hardware: { gpus: [GPU(8, 8)], cpu_threads: 8, ram_total_gb: 16 },
  models: [{ model: "mistral-7b", runtime: "ollama", loaded: true, max_concurrency: 1 }],
  update_state: "outdated",
  outdated: true,
  agent_version: "1.0.0",
  vram: { total_gb: 8, used_gb: 0, usable_gb: 8 },
});

export const PAUSE_BOX = worker({
  id: "w3",
  name: "pause-box",
  models: [{ model: "gemma-2b", runtime: "ollama", loaded: true, max_concurrency: 2 }],
  update_state: "updating",
  active_push: { operation_id: 7, model: "phi-4", state: "downloading", bytes_done: 42, bytes_total: 100, percent: 42 },
  pause: { paused_by: "admin", started_at: "2030-01-02T02:00:00Z", paused_until: "2030-01-02T04:30:00Z", duration_seconds: 7200, remaining_seconds: 5400 },
});

export const CLUSTER: Cluster = {
  workers: [GPU_BOX, ANA_LAPTOP, PAUSE_BOX],
  upstreams: [{ name: "openai-main", model: "gpt-x", provider: "openai", host: null, max_concurrency: null }],
};

const point = (t: string, local: number, upstream: number) => ({ t, local, upstream, real_tokens: (local + upstream) * 100, weighted_tokens: (local + upstream) * 120 });

export const overview = (patch: Partial<Overview> = {}): Overview => ({
  range: "24h",
  generated_at: "2030-01-02T03:04:05Z",
  bucket_seconds: 3600,
  cards: {
    workers: { available: true, online: 2, total: 3, offline: 1, timed_paused: 1 },
    vram: { available: true, used_gb: 14, usable_gb: 56, percent: 25 },
    jobs: { available: true, running: 2, queued: 5 },
    outdated: { available: true, count: 1 },
    error_rate: { available: true, done: 95, failed: 5, rate: 0.05 },
  },
  charts: {
    requests_tokens: {
      available: true,
      points: [point("2030-01-02T01:00:00Z", 3, 1), point("2030-01-02T02:00:00Z", 6, 2)],
      totals: { local: 9, upstream: 3, real_tokens: 1200, weighted_tokens: 1440, requests: 12 },
    },
    job_time: {
      available: true,
      points: [{ t: "2030-01-02T01:00:00Z", jobs: 4, p50_seconds: 2.5, p95_seconds: 9, queue_p95_seconds: 1 }],
      total_jobs: 4,
    },
    vram_per_worker: { available: true, workers: [{ worker_id: "w1", name: "gpu-box", used_gb: 14, usable_gb: 48 }] },
    jobs_by_model: { available: true, models: [{ model: "llama-70b", count: 7 }, { model: "qwen3", count: 2 }], others: 1, total: 10 },
  },
  alerts: [
    { kind: "outdated_agent", severity: "info", at: "2030-01-02T03:00:00Z", worker_id: "w2", worker_name: "ana-laptop", model: null, detail: {} },
    { kind: "too_large", severity: "warning", at: "2030-01-02T02:00:00Z", worker_id: "w1", worker_name: "gpu-box", model: "qwen3", detail: { fit_status: "too_large" } },
    { kind: "cert_expiry", severity: "critical", at: "2030-01-02T01:00:00Z", worker_id: null, worker_name: null, model: null, detail: { days_left: 5 } },
  ],
  ...patch,
});

export const EMPTY_CHARTS: Overview["charts"] = {
  requests_tokens: { available: true, points: [], totals: { local: 0, upstream: 0, real_tokens: 0, weighted_tokens: 0, requests: 0 } },
  job_time: { available: true, points: [], total_jobs: 0 },
  vram_per_worker: { available: true, workers: [] },
  jobs_by_model: { available: true, models: [], others: 0, total: 0 },
};

export const detailModel = (overrides: Partial<DetailModel> & Pick<DetailModel, "model">): DetailModel => ({
  installed: true,
  allocated: false,
  announced: true,
  size_bytes: 5 * 1024 ** 3,
  runtime: "ollama",
  loaded: false,
  max_concurrency: 2,
  fit_status: "fits",
  fit_reason: null,
  required_vram_gb: 6,
  usable_vram_gb: 24,
  gpu_residency: 1,
  fit_checked_at: null,
  ...overrides,
});

export const detailWorker = (overrides: Partial<DetailWorker> = {}): DetailWorker => ({
  id: "w1",
  name: "gpu-box",
  state: "online",
  connected: true,
  mode: "cluster",
  os: "linux",
  created_at: "2030-01-01T00:00:00Z",
  last_heartbeat_at: "2030-01-02T03:04:05Z",
  owner_user_id: null,
  owner_email: null,
  use_scope: null,
  hardware: { gpus: [{ name: "RTX 4090", vram_total_gb: 24, vram_free_gb: 20 }], cpu_threads: 16, ram_total_gb: 64 },
  security: { ollama_bound_to_loopback: true },
  disk_free_bytes: 200 * 1024 ** 3,
  vram: { total_gb: 24, used_gb: 4, usable_gb: 22 },
  agent: { agent_version: "1.2.0", update_state: "current", outdated: false, manifest_version: "1.2.0", last_attempt: null, auto_update_enabled: true },
  pause: null,
  active_jobs: 0,
  capacity: 4,
  ...overrides,
});

export const workerDetail = (overrides: Partial<WorkerDetail> = {}): WorkerDetail => ({
  worker: detailWorker(),
  models: [detailModel({ model: "llama3:8b", allocated: true }), detailModel({ model: "qwen3:8b" }), detailModel({ model: "big:70b", installed: false, announced: true, fit_status: "too_large", required_vram_gb: 48 })],
  installed_known: true,
  pending_allocations: [],
  active_push: null,
  operations: [],
  update_attempts: [],
  jobs: [],
  measurements: [],
  limits: { operations: 50, update_attempts: 10, jobs: 20, measurements: 100 },
  ...overrides,
});

export const preflight = (overrides: Partial<PushPreflight> = {}): PushPreflight => ({
  worker_id: "w1",
  model: "phi4:14b",
  verdict: "accepted",
  code: null,
  warnings: [],
  pending_warnings: [],
  fit_status: "fits",
  download_bytes: 9 * 1024 ** 3,
  vram: { gb: 10, source: "registry" },
  usable_gb: 22,
  has_gpu: true,
  disk_free_bytes: 200 * 1024 ** 3,
  storage_reserve_bytes: 10 * 1024 ** 3,
  registry: "ok",
  already_installed: false,
  catalog_state: "available",
  agent_version: "1.2.0",
  details: {},
  ...overrides,
});
