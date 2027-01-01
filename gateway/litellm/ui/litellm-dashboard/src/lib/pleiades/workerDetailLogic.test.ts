import { describe, expect, it } from "vitest";
import type { Benchmark, DetailModel, PushPreflight } from "./types";
import {
  allocationChanged,
  bytesPercent,
  canInstall,
  checkReference,
  checkRevision,
  isHuggingFaceReference,
  revisionBody,
  AUTO_RUNTIME,
  initialAllocation,
  measurementSummary,
  modelSuggestions,
  needsConfirmation,
  overrideBody,
  removeModelPath,
  setRuntime,
  toggleAllocation,
  typedNameMatches,
  uniqueWorkers,
  MAX_SUGGESTIONS,
} from "./workerDetailLogic";

const preflight = (over: Partial<PushPreflight>): PushPreflight => ({
  worker_id: "w1",
  model: "qwen3:8b",
  verdict: "accepted",
  code: null,
  warnings: [],
  pending_warnings: [],
  fit_status: "fits",
  download_bytes: 1,
  vram: { gb: 5, source: "registry" },
  usable_gb: 24,
  has_gpu: true,
  disk_free_bytes: 100,
  storage_reserve_bytes: 10,
  registry: "ok",
  already_installed: false,
  catalog_state: "available",
  agent_version: "1.0.0",
  details: {},
  ...over,
});

const bench = (over: Partial<Benchmark>): Benchmark => ({
  worker_id: "w1",
  worker_name: "box",
  model: "m",
  runtime: "ollama",
  concurrency: 1,
  tokens_per_second: 10,
  ttft_p50_ms: 1,
  ttft_p95_ms: 2,
  peak_vram_gb: 3,
  fits: true,
  at: null,
  ...over,
});

describe("checkReference", () => {
  it.each([
    ["", "empty"],
    ["qwen3:8b", "valid"],
    ["library/qwen3", "valid"],
    ["Qwen3", "invalid"],
    ["qwen3:", "invalid"],
    ["a b", "invalid"],
    ["a/b/c", "invalid"],
    ["gpt-oss:120b-cloud", "cloud"],
    ["kimi:CLOUD", "cloud"],
  ])("classifies %j as %s", (raw, expected) => {
    expect(checkReference(raw)).toBe(expected);
  });
});

const COMMIT = "0123456789abcdef0123456789abcdef01234567";
describe("Hugging Face references and revisions", () => {
  it.each([
    ["hf.co/acme/tiny-gguf:Q4_K_M", "valid"],
    ["huggingface.co/Acme/Tiny.gguf", "valid"],
    ["hf.co/acme/../x", "invalid"],
    ["hf.co/acme/tiny/x", "invalid"],
    ["hf.co/acme/tiny-gguf-cloud", "cloud"],
  ])("classifies %j as %s", (raw, expected) => {
    expect(checkReference(raw)).toBe(expected);
  });
  it("needs a 40-character hexadecimal commit id only for a Hugging Face reference", () => {
    expect(isHuggingFaceReference("qwen3:8b")).toBe(false);
    expect(checkRevision("qwen3:8b", "")).toBe("not_needed");
    expect(checkRevision("hf.co/acme/tiny", "")).toBe("empty");
    expect(checkRevision("hf.co/acme/tiny", "main")).toBe("invalid");
    expect(checkRevision("hf.co/acme/tiny", COMMIT.slice(0, 39))).toBe("invalid");
    expect(checkRevision("hf.co/acme/tiny", `${COMMIT.slice(0, 39)}g`)).toBe("invalid");
    expect(checkRevision("hf.co/acme/tiny", COMMIT)).toBe("valid");
  });
  it("sends the commit id in lower case, and only for a Hugging Face reference", () => {
    expect(revisionBody("hf.co/acme/tiny", ` ${COMMIT.toUpperCase()} `)).toBe(COMMIT);
    expect(revisionBody("qwen3:8b", COMMIT)).toBeUndefined();
  });
});
describe("modelSuggestions", () => {
  const sources = { catalog: ["qwen3:8b", "llama3"], cluster: ["qwen3:8b", "mistral"], curated: ["qwen3:8b", "gemma3"] };

  it("labels a model with every source that holds it", () => {
    const [first] = modelSuggestions("qwen", sources);
    expect(first).toEqual({ model: "qwen3:8b", sources: ["catalog", "cluster", "curated"] });
  });

  it("filters by a case-insensitive substring and sorts by name", () => {
    expect(modelSuggestions("A", sources).map((s) => s.model)).toEqual(["gemma3", "llama3", "mistral"]);
  });

  it("caps the list", () => {
    const many = { catalog: Array.from({ length: 30 }, (_, i) => `m${i}`), cluster: [], curated: [] };
    expect(modelSuggestions("", many)).toHaveLength(MAX_SUGGESTIONS);
  });
});

describe("push flow decisions", () => {
  it("asks for confirmation only when the verdict is override_required", () => {
    expect(needsConfirmation(preflight({ verdict: "override_required" }))).toBe(true);
    expect(needsConfirmation(preflight({ verdict: "accepted" }))).toBe(false);
  });

  it("refuses to install a refused or already installed model", () => {
    expect(canInstall(preflight({ verdict: "refused" }))).toBe(false);
    expect(canInstall(preflight({ already_installed: true }))).toBe(false);
    expect(canInstall(preflight({}))).toBe(true);
  });

  it("sends the pending warnings only after the admin confirmed", () => {
    const pending = preflight({ verdict: "override_required", pending_warnings: ["too_large"] });
    expect(overrideBody(pending, false)).toEqual([]);
    expect(overrideBody(pending, true)).toEqual(["too_large"]);
  });
});

describe("allocation draft", () => {
  const rows = [
    { model: "a", allocated: true, runtime: "vllm" },
    { model: "b", allocated: false, runtime: null },
  ] as DetailModel[];

  it("starts from the allocated models with the runtime the admin chose, else the Worker preference", () => {
    expect(initialAllocation(rows, { a: "vllm" })).toEqual([{ model: "a", runtime: "vllm" }]);
    expect(initialAllocation(rows)).toEqual([{ model: "a", runtime: AUTO_RUNTIME }]);
    expect(AUTO_RUNTIME).toBe("");
  });

  it("adds, removes and changes the runtime of one model", () => {
    const added = toggleAllocation([], "b", true, "ollama");
    expect(added).toEqual([{ model: "b", runtime: "ollama" }]);
    expect(setRuntime(added, "b", "vllm")).toEqual([{ model: "b", runtime: "vllm" }]);
    expect(toggleAllocation(added, "b", false, "ollama")).toEqual([]);
  });

  it("detects a change regardless of order", () => {
    const one = [{ model: "a", runtime: "x" }, { model: "b", runtime: "y" }];
    expect(allocationChanged([...one].reverse(), one)).toBe(false);
    expect(allocationChanged(setRuntime(one, "a", "z"), one)).toBe(true);
  });
});

describe("small helpers", () => {
  it("computes a whole percent and none without a total", () => {
    expect(bytesPercent(50, 200)).toBe(25);
    expect(bytesPercent(300, 200)).toBe(100);
    expect(bytesPercent(5, null)).toBeNull();
    expect(bytesPercent(5, 0)).toBeNull();
  });

  it("requires the exact worker name", () => {
    expect(typedNameMatches("gpu-box", "gpu-box")).toBe(true);
    expect(typedNameMatches("GPU-box", "gpu-box")).toBe(false);
    expect(typedNameMatches("gpu-box ", "gpu-box")).toBe(false);
  });

  it("encodes the model reference in the removal path", () => {
    expect(removeModelPath("w 1", "lib/qwen3:8b")).toBe("/pleiades/admin/workers/w%201/models/lib%2Fqwen3%3A8b");
  });

  it("lists each linked worker once, by name", () => {
    expect(uniqueWorkers([[{ id: "2", name: "b" }, { id: "1", name: "a" }], [{ id: "2", name: "b" }]])).toEqual([{ id: "1", name: "a" }, { id: "2", name: "b" }]);
  });
});

describe("measurementSummary", () => {
  it("counts the rows of the model and names the fastest that fits", () => {
    const summary = measurementSummary(
      [bench({ tokens_per_second: 12 }), bench({ worker_id: "w2", worker_name: "fast", tokens_per_second: 40 }), bench({ worker_id: "w3", worker_name: "big", tokens_per_second: 99, fits: false }), bench({ model: "other", tokens_per_second: 500 })],
      "m",
    );
    expect(summary.count).toBe(3);
    expect(summary.best).toEqual({ tokens_per_second: 40, worker_id: "w2", worker_name: "fast" });
  });

  it("has no best when nothing fits", () => {
    expect(measurementSummary([bench({ fits: false })], "m")).toEqual({ count: 1, best: null });
    expect(measurementSummary([], "m")).toEqual({ count: 0, best: null });
  });
});

