import { describe, expect, it } from "vitest";
import {
  allocationDraft,
  auditQuery,
  fastestWorker,
  groupBenchmarks,
  loadPercent,
  parseLimit,
  requiredVram,
  usagePercent,
  vramSummary,
} from "./logic";
import type { Benchmark, Profile } from "./types";

const bench = (worker: string, level: number, tps: number | null, fits = true): Benchmark => ({
  worker_id: worker,
  worker_name: worker,
  model: "m",
  runtime: "ollama",
  concurrency: level,
  tokens_per_second: tps,
  ttft_p50_ms: 10,
  ttft_p95_ms: 20,
  peak_vram_gb: 5,
  fits,
  at: null,
});

describe("cluster figures", () => {
  it("adds the VRAM of every GPU", () => {
    const hardware = { gpus: [{ name: "a", vram_total_gb: 24, vram_free_gb: 10 }, { name: "b", vram_total_gb: 8, vram_free_gb: 8 }] };
    expect(vramSummary(hardware)).toEqual({ total: 32, free: 18 });
    expect(vramSummary({})).toEqual({ total: 0, free: 0 });
  });

  it("caps the load at 100 percent and treats no capacity as idle", () => {
    expect(loadPercent(1, 4)).toBe(25);
    expect(loadPercent(9, 4)).toBe(100);
    expect(loadPercent(3, 0)).toBe(0);
  });
});

describe("quota windows", () => {
  it("has no percentage without a limit", () => {
    expect(usagePercent({ used: 5, limit: null, exceeded: false })).toBeNull();
    expect(usagePercent({ used: 50, limit: 200, exceeded: false })).toBe(25);
    expect(usagePercent({ used: 500, limit: 200, exceeded: true })).toBe(100);
  });

  it("reads an empty limit as the default and flags text that is not a non-negative number", () => {
    expect(parseLimit("")).toBeNull();
    expect(parseLimit(" 1500 ")).toBe(1500);
    expect(parseLimit("-1")).toBe("invalid");
    expect(parseLimit("abc")).toBe("invalid");
  });
});

describe("benchmark comparison", () => {
  it("puts each machine on one row and the concurrency levels on columns", () => {
    const [group] = groupBenchmarks([bench("b", 4, 30), bench("a", 1, 12), bench("a", 4, 25), bench("b", 1, 20)]);
    expect(group.levels).toEqual([1, 4]);
    expect(group.rows.map((r) => r.worker)).toEqual(["a", "b"]);
    expect(group.rows[0].levels.get(4)?.tokens_per_second).toBe(25);
  });

  it("names the fastest machine only when there is something to compare, and ignores a machine where it does not fit", () => {
    const [group] = groupBenchmarks([bench("a", 1, 12), bench("b", 1, 20), bench("c", 1, 99, false)]);
    expect(fastestWorker(group, 1)).toBe("b/ollama");
    const [alone] = groupBenchmarks([bench("a", 1, 12)]);
    expect(fastestWorker(alone, 1)).toBeNull();
  });
});

describe("allocation", () => {
  it("keeps the runtime a worker announced for each allocated model", () => {
    const worker = {
      worker_id: "w",
      name: "w",
      state: "online",
      owner_email: null,
      vram_total_gb: 1,
      vram_free_gb: 1,
      allocations: [{ model: "x", state: "active", requested_by: "a" }, { model: "y", state: "active", requested_by: "a" }],
      announced: [
        {
          model: "x",
          runtime: "vllm",
          fit_status: "fits" as const,
          fit_reason: null,
          required_vram_gb: 1,
          usable_vram_gb: 1,
          gpu_residency: null,
          fit_checked_at: null,
        },
      ],
    };
    expect(allocationDraft(worker, "ollama")).toEqual([
      { model: "x", runtime: "vllm" },
      { model: "y", runtime: "ollama" },
    ]);
  });

  it("reads the VRAM of a profile by runtime, or by quantization when the figure is a table", () => {
    const base = { quantization: "q4", vram_gb: { ollama: 6, vllm: { q4: 9, q8: 14 } } } as unknown as Profile;
    expect(requiredVram(base, "ollama")).toBe(6);
    expect(requiredVram(base, "vllm")).toBe(9);
    expect(requiredVram({ ...base, quantization: "q2" }, "vllm")).toBeNull();
    expect(requiredVram(null, "ollama")).toBeNull();
  });
});

describe("audit query", () => {
  it("sends only the filters that were filled, as UTC instants", () => {
    const url = new URL(auditQuery({ actor: " ana@example.org ", action: "", since: "2026-01-02T03:04", until: "" }), "http://x");
    expect(url.pathname).toBe("/pleiades/admin/audit");
    expect(url.searchParams.get("actor")).toBe("ana@example.org");
    expect(url.searchParams.has("action")).toBe(false);
    expect(url.searchParams.get("since")).toBe(new Date("2026-01-02T03:04").toISOString());
    expect(url.searchParams.has("until")).toBe(false);
  });
});
