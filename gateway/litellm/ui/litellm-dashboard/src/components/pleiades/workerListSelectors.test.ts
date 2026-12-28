import { describe, expect, it } from "vitest";
import { DEFAULT_QUERY, hasActiveFilters, selectWorkers, type WorkerListQuery, type WorkerListRow } from "./workerListSelectors";

function row(over: Partial<WorkerListRow> & { id: string }): WorkerListRow {
  return {
    name: over.id,
    state: "online",
    owner_label: null,
    models: [],
    outdated: false,
    last_heartbeat_at: null,
    vram_total_gb: 0,
    paused: false,
    ...over,
  };
}

const query = (over: Partial<WorkerListQuery>): WorkerListQuery => ({ ...DEFAULT_QUERY, ...over });
const ids = (rows: WorkerListRow[]) => rows.map((r) => r.id);

const fleet = [
  row({ id: "b", name: "Beta", state: "offline", vram_total_gb: 8, last_heartbeat_at: "2030-01-01T00:00:00Z" }),
  row({ id: "a", name: "alpha", owner_label: "ana@example", models: ["qwen3:8b"], vram_total_gb: 24, last_heartbeat_at: "2030-01-02T00:00:00Z" }),
  row({ id: "c", name: "Charlie", state: "paused", paused: true, outdated: true, vram_total_gb: 16 }),
  row({ id: "d", name: "delta", state: "revoked" }),
];

describe("selectWorkers", () => {
  it("lists online workers first and then by name by default", () => {
    expect(ids(selectWorkers(fleet, DEFAULT_QUERY))).toEqual(["a", "c", "b", "d"]);
  });

  it("filters by state, where paused means a timed pause and online excludes it", () => {
    expect(ids(selectWorkers(fleet, query({ state: "paused" })))).toEqual(["c"]);
    expect(ids(selectWorkers(fleet, query({ state: "online" })))).toEqual(["a"]);
    expect(ids(selectWorkers(fleet, query({ state: "offline" })))).toEqual(["b"]);
    expect(ids(selectWorkers(fleet, query({ state: "revoked" })))).toEqual(["d"]);
  });

  it("filters by ownership and by outdated only", () => {
    expect(ids(selectWorkers(fleet, query({ ownership: "personal" })))).toEqual(["a"]);
    expect(ids(selectWorkers(fleet, query({ ownership: "shared" })))).toEqual(["c", "b", "d"]);
    expect(ids(selectWorkers(fleet, query({ outdatedOnly: true })))).toEqual(["c"]);
  });

  it("searches name, owner and loaded model names without regard to case", () => {
    expect(ids(selectWorkers(fleet, query({ search: "ALPHA" })))).toEqual(["a"]);
    expect(ids(selectWorkers(fleet, query({ search: "ANA@" })))).toEqual(["a"]);
    expect(ids(selectWorkers(fleet, query({ search: "qwen3" })))).toEqual(["a"]);
    expect(selectWorkers(fleet, query({ search: "nothing" }))).toEqual([]);
  });

  it("sorts by heartbeat with the most recent first and by VRAM with the largest first", () => {
    expect(ids(selectWorkers(fleet, query({ sort: "heartbeat" }))).slice(0, 2)).toEqual(["a", "b"]);
    expect(ids(selectWorkers(fleet, query({ sort: "vram" }))).slice(0, 3)).toEqual(["a", "c", "b"]);
    expect(ids(selectWorkers(fleet, query({ sort: "vram", order: "asc" }))).slice(-1)).toEqual(["a"]);
  });

  it("breaks a tie on the name with the online worker first", () => {
    const tied = [row({ id: "x", name: "same", state: "offline" }), row({ id: "y", name: "Same" })];
    expect(ids(selectWorkers(tied, query({ sort: "name" })))).toEqual(["y", "x"]);
  });

  it("does not change the list it receives", () => {
    const copy = [...fleet];
    selectWorkers(fleet, query({ sort: "vram" }));
    expect(fleet).toEqual(copy);
  });
});

describe("hasActiveFilters", () => {
  it("is false for the default query and true when any filter is set", () => {
    expect(hasActiveFilters(DEFAULT_QUERY)).toBe(false);
    expect(hasActiveFilters(query({ search: " x " }))).toBe(true);
    expect(hasActiveFilters(query({ outdatedOnly: true }))).toBe(true);
    expect(hasActiveFilters(query({ sort: "vram" }))).toBe(false);
  });
});
