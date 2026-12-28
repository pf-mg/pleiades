import { describe, expect, it } from "vitest";
import { ANA_LAPTOP, GPU_BOX, PAUSE_BOX, overview } from "@/components/pleiades/fleetTestData";
import { alertHref, alertTitle, modelBars, pauseRemaining, ratioPercent, toWorkerListRow, visibleAlerts, vramBars, workerHref } from "./logic";
import type { OverviewAlert } from "./types";

const alert = (patch: Partial<OverviewAlert>): OverviewAlert => ({
  kind: "worker_offline",
  severity: "warning",
  at: "2030-01-02T03:00:00Z",
  worker_id: "w1",
  worker_name: "gpu-box",
  model: null,
  detail: {},
  ...patch,
});

describe("visibleAlerts", () => {
  it("orders by severity and then newest first, and keeps at most 10", () => {
    const list = [
      alert({ severity: "info", at: "2030-01-02T05:00:00Z" }),
      alert({ severity: "warning", at: "2030-01-02T01:00:00Z" }),
      alert({ severity: "critical", at: "2030-01-02T00:00:00Z" }),
      alert({ severity: "warning", at: "2030-01-02T02:00:00Z" }),
    ];
    expect(visibleAlerts(list).map((a) => [a.severity, a.at])).toEqual([
      ["critical", "2030-01-02T00:00:00Z"],
      ["warning", "2030-01-02T02:00:00Z"],
      ["warning", "2030-01-02T01:00:00Z"],
      ["info", "2030-01-02T05:00:00Z"],
    ]);
    expect(visibleAlerts(Array.from({ length: 25 }, (_, i) => alert({ at: `2030-01-02T03:${String(i).padStart(2, "0")}:00Z` })))).toHaveLength(10);
  });

  it("does not change the list it receives", () => {
    const list = overview().alerts;
    const before = list.map((a) => a.kind);
    visibleAlerts(list);
    expect(list.map((a) => a.kind)).toEqual(before);
  });
});

describe("alert links and titles", () => {
  it("links each alert to the place where the Admin acts, and an alert without a place has no link", () => {
    expect(alertHref(alert({ kind: "too_large", worker_id: "w9" }))).toContain("worker=w9&tab=models");
    expect(alertHref(alert({ kind: "operation_failed", worker_id: "w9" }))).toContain("worker=w9&tab=activity");
    expect(alertHref(alert({ kind: "worker_offline", worker_id: "w9" }))).toMatch(/worker=w9$/);
    expect(alertHref(alert({ kind: "job_queued", worker_id: null }))).toContain("jobs=true#cluster-jobs");
    expect(alertHref(alert({ kind: "cert_expiry", worker_id: null }))).toBeNull();
  });

  it("picks the title by what the alert says, not only by its kind", () => {
    expect(alertTitle(alert({ kind: "too_large", detail: { fit_status: "offloaded" } })).key).toMatch(/offloaded$/);
    expect(alertTitle(alert({ kind: "too_large", detail: { fit_status: "too_large" } })).key).toMatch(/too_large$/);
    expect(alertTitle(alert({ kind: "operation_failed", detail: { source: "update", state: "rolled_back" } })).key).toMatch(/update_rolled_back$/);
    expect(alertTitle(alert({ kind: "operation_failed", detail: { source: "update", state: "failed" } })).key).toMatch(/update_failed$/);
    expect(alertTitle(alert({ kind: "operation_failed", detail: { source: "operation", state: "failed" }, model: "qwen3" }))).toMatchObject({
      key: expect.stringMatching(/operation_failed$/),
      values: { model: "qwen3", worker: "gpu-box" },
    });
    expect(alertTitle(alert({ kind: "cert_expiry", detail: { days_left: -2 } })).key).toMatch(/cert_expired$/);
    expect(alertTitle(alert({ kind: "cert_expiry", detail: { days_left: 6 } })).values).toEqual({ count: 6 });
    expect(alertTitle(alert({ kind: "job_queued", worker_id: null, model: "m", detail: { count: 3, wait_seconds: 400 } }))).toMatchObject({ values: { count: 3, model: "m" }, waitSeconds: 400 });
  });
});

describe("worker list row", () => {
  it("labels the owner by the owner id and keeps the e-mail as the label only", () => {
    expect(toWorkerListRow(ANA_LAPTOP).owner_label).toBe("ana@example.com");
    expect(toWorkerListRow({ ...ANA_LAPTOP, owner_email: null }).owner_label).toBe(ANA_LAPTOP.owner_user_id);
    expect(toWorkerListRow(GPU_BOX).owner_label).toBeNull();
  });

  it("marks a timed pause and an outdated agent, and searches every announced model", () => {
    expect(toWorkerListRow(PAUSE_BOX).paused).toBe(true);
    expect(toWorkerListRow(GPU_BOX).paused).toBe(false);
    expect(toWorkerListRow(ANA_LAPTOP).outdated).toBe(true);
    expect(toWorkerListRow(GPU_BOX).models).toEqual(["llama-70b", "qwen3"]);
    expect(toWorkerListRow(GPU_BOX).vram_total_gb).toBe(48);
  });

  it("builds the detail link with the tab and the add flag only when asked", () => {
    expect(workerHref("a b")).toMatch(/worker=a\+b$/);
    expect(workerHref("w1", { tab: "settings" })).toContain("worker=w1&tab=settings");
    expect(workerHref("w1", { tab: "models", add: true })).toContain("tab=models&add=1");
  });
});

describe("cluster chart and countdown helpers", () => {
  it("counts the pause down from the Gateway figure and never goes below zero", () => {
    expect(pauseRemaining(5400, 1_000, 1_000)).toBe(5400);
    expect(pauseRemaining(5400, 1_000, 61_999)).toBe(5340);
    expect(pauseRemaining(30, 1_000, 500_000)).toBe(0);
  });

  it("splits VRAM into used and free of the usable amount, with no negative free part", () => {
    expect(vramBars([{ name: "a", used_gb: 10, usable_gb: 24 }])[0].free_gb).toBe(14);
    expect(vramBars([{ name: "a", used_gb: 30, usable_gb: 24 }])[0].free_gb).toBe(0);
  });

  it("adds the others bar only when there are other jobs", () => {
    expect(modelBars([{ model: "a", count: 2 }], 0, "Others")).toEqual([{ model: "a", count: 2 }]);
    expect(modelBars([{ model: "a", count: 2 }], 5, "Others")).toEqual([{ model: "a", count: 2 }, { model: "Others", count: 5 }]);
  });

  it("keeps a ratio between 0 and 100 and zero without a total", () => {
    expect(ratioPercent(1, 0)).toBe(0);
    expect(ratioPercent(50, 25)).toBe(100);
    expect(ratioPercent(1, 3)).toBe(33);
  });
});
