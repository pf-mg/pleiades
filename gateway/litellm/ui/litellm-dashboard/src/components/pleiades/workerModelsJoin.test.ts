import { describe, expect, it } from "vitest";
import { joinWorkerModels } from "./workerModelsJoin";

describe("joinWorkerModels", () => {
  it("returns one row per name with a flag for each source that holds it", () => {
    const rows = joinWorkerModels(
      [{ model: "b:1", size_bytes: 5 }, { model: "a:1", size_bytes: 7 }],
      [{ model: "a:1" }, { model: "c:1" }],
      [{ model: "a:1", runtime: "ollama", fit_status: "fits", required_vram_gb: 6 }, { model: "d:1", runtime: "ollama" }],
    );
    expect(rows.map((r) => [r.model, r.installed, r.allocated, r.announced])).toEqual([
      ["a:1", true, true, true],
      ["b:1", true, false, false],
      ["c:1", false, true, false],
      ["d:1", false, false, true],
    ]);
    expect(rows[0]).toMatchObject({ size_bytes: 7, fit_status: "fits", required_vram_gb: 6, runtime: "ollama" });
    expect(rows[1]).toMatchObject({ size_bytes: 5, fit_status: null, runtime: null });
  });

  it("keeps one row for a model announced under two runtimes and takes the first runtime by name", () => {
    const rows = joinWorkerModels([], [], [{ model: "m", runtime: "vllm", fit_status: "too_large" }, { model: "m", runtime: "ollama", fit_status: "fits" }]);
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ runtime: "ollama", fit_status: "fits" });
  });

  it("returns no rows when every source is empty", () => {
    expect(joinWorkerModels([], [], [])).toEqual([]);
  });
});
