import { describe, expect, it } from "vitest";
import {
  addScopeRow,
  canSaveSchedule,
  checkNewModel,
  detailPairs,
  draftsOf,
  minutesOf,
  rotatePayload,
  rotateValid,
  safetyStateOf,
  scheduleChanged,
  schedulePayload,
  scopePayload,
  scopeRows,
  setRowAuthorized,
  setRowConcurrency,
  timeOf,
  windowIssues,
  type WindowDraft,
} from "./workerControlLogic";

const window = (weekday: number, start: string, end: string): WindowDraft => ({ weekday, start, end });

describe("safety", () => {
  it("counts a missing state as ok and keeps any state the Worker reports", () => {
    expect(safetyStateOf(undefined)).toBe("ok");
    expect(safetyStateOf("")).toBe("ok");
    expect(safetyStateOf("degraded")).toBe("degraded");
  });

  it("lists only scalar details, in key order, and leaves nested values out", () => {
    const detail = { b: 1, a: "x", c: { deep: true }, d: false };
    expect(detailPairs(detail)).toEqual([
      ["a", "x"],
      ["b", "1"],
      ["d", "false"],
    ]);
  });
});

describe("model scope payload", () => {
  const saved = scopeRows([{ model: "alpha", authorization: "authorized", max_concurrency: 2 }], ["alpha", "beta"]);

  it("lists the stored entries and the models of the Worker that have none, unset and not authorized", () => {
    expect(saved).toEqual([
      { model: "alpha", stored: true, authorized: true, concurrency: "2" },
      { model: "beta", stored: false, authorized: false, concurrency: "" },
    ]);
  });

  it("sends nothing when nothing changed, so an unset row stays unset", () => {
    expect(scopePayload(saved, saved)).toBeNull();
  });

  it("sends only the changed rows, with the full entry", () => {
    const draft = setRowAuthorized(setRowConcurrency(saved, "alpha", ""), "beta", true);
    expect(scopePayload(draft, saved)).toEqual({
      models: [
        { model: "alpha", authorization: "authorized", max_concurrency: null },
        { model: "beta", authorization: "authorized", max_concurrency: null },
      ],
    });
  });

  it("can turn an authorization off", () => {
    expect(scopePayload(setRowAuthorized(saved, "alpha", false), saved)?.models).toEqual([
      { model: "alpha", authorization: "not_authorized", max_concurrency: 2 },
    ]);
  });

  it.each(["0", "1025", "-1", "1.5", "abc"])("refuses the concurrency %s", (value) => {
    expect(scopePayload(setRowConcurrency(saved, "alpha", value), saved)).toBeNull();
  });

  it("adds a typed model once, trimmed, and sends it as a new row", () => {
    expect(checkNewModel(saved, "  ")).toBe("empty");
    expect(checkNewModel(saved, "alpha")).toBe("duplicate");
    expect(checkNewModel(saved, "x".repeat(201))).toBe("too_long");
    const draft = addScopeRow(saved, " gamma ");
    expect(draft.map((row) => row.model)).toEqual(["alpha", "beta", "gamma"]);
    expect(scopePayload(draft, saved)?.models).toEqual([{ model: "gamma", authorization: "authorized", max_concurrency: null }]);
  });
});

describe("schedule", () => {
  it("reads times, including the end of the day, and refuses anything else", () => {
    expect(minutesOf("08:30")).toBe(510);
    expect(minutesOf("24:00")).toBe(1440);
    expect(minutesOf("24:01")).toBeNull();
    expect(minutesOf("12:60")).toBeNull();
    expect(minutesOf("noon")).toBeNull();
    expect(timeOf(1440)).toBe("24:00");
    expect(timeOf(5)).toBe("00:05");
  });

  it("builds the windows in UTC minutes, sorted by day and start", () => {
    expect(schedulePayload([window(2, "10:00", "12:00"), window(0, "23:00", "24:00"), window(0, "08:00", "09:30")])).toEqual({
      windows: [
        { weekday: 0, start_minute: 480, end_minute: 570 },
        { weekday: 0, start_minute: 1380, end_minute: 1440 },
        { weekday: 2, start_minute: 600, end_minute: 720 },
      ],
    });
  });

  it("reports the problem of each window and blocks saving", () => {
    const drafts = [window(0, "08:00", "10:00"), window(0, "09:00", "11:00"), window(1, "10:00", "10:00"), window(1, "25:00", "26:00"), window(3, "08:00", "09:00")];
    expect(windowIssues(drafts)).toEqual(["overlap", "overlap", "end_before_start", "invalid_time", null]);
    expect(canSaveSchedule(drafts)).toBe(false);
    expect(schedulePayload(drafts)).toBeNull();
  });

  it("lets two windows of the same day touch and windows of different days share hours", () => {
    expect(windowIssues([window(0, "08:00", "09:00"), window(0, "09:00", "10:00"), window(1, "08:00", "09:00")])).toEqual([null, null, null]);
  });

  it("clears the schedule with an empty list and detects a change against the saved one", () => {
    const saved = [{ weekday: 1, start_minute: 60, end_minute: 120 }];
    expect(schedulePayload([])).toEqual({ windows: [] });
    expect(scheduleChanged(draftsOf(saved), saved)).toBe(false);
    expect(scheduleChanged([], saved)).toBe(true);
  });
});

describe("rotation payload", () => {
  it("sends only the filled fields", () => {
    expect(rotatePayload({ overlapHours: "", expiresInHours: "" })).toEqual({});
    expect(rotatePayload({ overlapHours: " 12 ", expiresInHours: "720.5" })).toEqual({ overlap_hours: 12, expires_in_hours: 720.5 });
  });

  it.each(["0", "-1", "abc", "8760", "1e3"])("refuses %s hours", (value) => {
    expect(rotateValid({ overlapHours: value, expiresInHours: "" })).toBe(false);
    expect(rotatePayload({ overlapHours: "", expiresInHours: value })).toBeNull();
  });
});
