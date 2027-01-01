import type { ModelAuthorization, ModelScopeEntry, RotateResult, ScheduleWindow } from "./types";

const worker = (workerId: string): string => `/pleiades/admin/workers/${encodeURIComponent(workerId)}`;
export const safetyEventsPath = (workerId: string): string => `${worker(workerId)}/safety-events`;
export const scopePath = (workerId: string): string => `${worker(workerId)}/scope`;
export const schedulePath = (workerId: string): string => `${worker(workerId)}/schedule`;
export const rotatePath = (workerId: string): string => `${worker(workerId)}/rotate`;

// -- safety --

export const SAFETY_OK = "ok";
export const SAFETY_STATES = ["ok", "degraded", "cooldown"] as const;
export const MAX_DETAIL_PAIRS = 6;

/** The state the Worker reports. A worker that never reported one, or an old Gateway, counts as `ok`. */
export const safetyStateOf = (state: string | null | undefined): string => (state && state !== "" ? state : SAFETY_OK);

export const isSafetyKnown = (state: string): boolean => (SAFETY_STATES as readonly string[]).includes(state);

/** The scalar values of an event detail as `key: value` pairs, in key order. Nested values are left out. */
export const detailPairs = (detail: Record<string, unknown>): [string, string][] =>
  Object.entries(detail)
    .filter(([, value]) => ["string", "number", "boolean"].includes(typeof value))
    .sort(([a], [b]) => a.localeCompare(b))
    .slice(0, MAX_DETAIL_PAIRS)
    .map(([key, value]) => [key, String(value)]);

// -- model scope --

export const MAX_SCOPE_CONCURRENCY = 1024;
export const MAX_MODEL_NAME = 200;

export interface ScopeRow {
  model: string;
  /** The Gateway holds an entry for this model. */
  stored: boolean;
  authorized: boolean;
  /** Empty: no limit. */
  concurrency: string;
}

/** A stored entry, plus one unset row for every model the Worker knows that has no entry. Sorted by name. */
export const scopeRows = (entries: readonly ModelScopeEntry[], knownModels: readonly string[]): ScopeRow[] => {
  const rows = new Map<string, ScopeRow>();
  for (const model of knownModels) {
    const unset: ScopeRow = { model, stored: false, authorized: false, concurrency: "" };
    rows.set(model, unset);
  }
  for (const entry of entries) {
    const stored: ScopeRow = {
      model: entry.model,
      stored: true,
      authorized: entry.authorization === "authorized",
      concurrency: entry.max_concurrency === null ? "" : String(entry.max_concurrency),
    };
    rows.set(entry.model, stored);
  }
  return [...rows.values()].sort((a, b) => a.model.localeCompare(b.model));
};

/** `null` means no limit, `"invalid"` a value outside 1 to 1024. */
export const parseScopeConcurrency = (text: string): number | null | "invalid" => {
  const value = text.trim();
  if (value === "") return null;
  if (!/^\d+$/.test(value)) return "invalid";
  const parsed = Number(value);
  return parsed >= 1 && parsed <= MAX_SCOPE_CONCURRENCY ? parsed : "invalid";
};

export const setRowAuthorized = (rows: readonly ScopeRow[], model: string, authorized: boolean): ScopeRow[] =>
  rows.map((row) => (row.model === model ? { ...row, authorized } : row));

export const setRowConcurrency = (rows: readonly ScopeRow[], model: string, concurrency: string): ScopeRow[] =>
  rows.map((row) => (row.model === model ? { ...row, concurrency } : row));

export type NewModelCheck = "empty" | "too_long" | "duplicate" | "valid";

export const checkNewModel = (rows: readonly ScopeRow[], raw: string): NewModelCheck => {
  const name = raw.trim();
  if (name === "") return "empty";
  if (name.length > MAX_MODEL_NAME) return "too_long";
  return rows.some((row) => row.model === name) ? "duplicate" : "valid";
};

/** A new row the admin typed. It is not stored until it is saved. */
export const addScopeRow = (rows: readonly ScopeRow[], raw: string): ScopeRow[] =>
  checkNewModel(rows, raw) === "valid"
    ? [...rows, { model: raw.trim(), stored: false, authorized: true, concurrency: "" }].sort((a, b) => a.model.localeCompare(b.model))
    : [...rows];

const sameRow = (a: ScopeRow, b: ScopeRow): boolean =>
  a.authorized === b.authorized && parseScopeConcurrency(a.concurrency) === parseScopeConcurrency(b.concurrency);

/** Rows that differ from the saved ones, or that are new. An unchanged unset row is not sent. */
export const changedRows = (draft: readonly ScopeRow[], saved: readonly ScopeRow[]): ScopeRow[] => {
  const before = new Map(saved.map((row) => [row.model, row]));
  return draft.filter((row) => {
    const old = before.get(row.model);
    return old === undefined || !sameRow(row, old);
  });
};

export const invalidConcurrencyModels = (draft: readonly ScopeRow[]): string[] =>
  draft.filter((row) => parseScopeConcurrency(row.concurrency) === "invalid").map((row) => row.model);

export interface ScopePayload {
  models: { model: string; authorization: ModelAuthorization; max_concurrency: number | null }[];
}

/** The body of `PUT .../scope`: only the changed rows. `null` when nothing changed or a value is invalid. */
export const scopePayload = (draft: readonly ScopeRow[], saved: readonly ScopeRow[]): ScopePayload | null => {
  if (invalidConcurrencyModels(draft).length > 0) return null;
  const changed = changedRows(draft, saved);
  if (changed.length === 0) return null;
  return {
    models: changed.map((row) => ({
      model: row.model,
      authorization: row.authorized ? "authorized" : "not_authorized",
      max_concurrency: parseScopeConcurrency(row.concurrency) as number | null,
    })),
  };
};

// -- schedule (UTC) --

export const MINUTES_PER_DAY = 1440;
export const MAX_WINDOWS = 100;
export const WEEKDAYS = [0, 1, 2, 3, 4, 5, 6] as const;

export interface WindowDraft {
  weekday: number;
  /** `HH:MM`, 00:00 to 23:59. */
  start: string;
  /** `HH:MM`, 00:01 to 24:00. */
  end: string;
}

export const DEFAULT_WINDOW: WindowDraft = { weekday: 0, start: "08:00", end: "18:00" };

const TIME = /^(\d{1,2}):(\d{2})$/;

/** Minutes of the day for `HH:MM` (24:00 is 1440), or `null` for text that is not a time. */
export const minutesOf = (text: string): number | null => {
  const match = TIME.exec(text.trim());
  if (!match) return null;
  const hours = Number(match[1]);
  const minutes = Number(match[2]);
  if (minutes > 59 || hours > 24 || (hours === 24 && minutes !== 0)) return null;
  return hours * 60 + minutes;
};

export const timeOf = (minute: number): string =>
  `${String(Math.floor(minute / 60)).padStart(2, "0")}:${String(minute % 60).padStart(2, "0")}`;

export const sortWindows = <T extends { weekday: number; start_minute: number }>(windows: readonly T[]): T[] =>
  [...windows].sort((a, b) => a.weekday - b.weekday || a.start_minute - b.start_minute);

export const draftsOf = (windows: readonly ScheduleWindow[]): WindowDraft[] =>
  sortWindows(windows).map((w) => ({ weekday: w.weekday, start: timeOf(w.start_minute), end: timeOf(w.end_minute) }));

export type WindowIssue = "invalid_time" | "end_before_start" | "overlap";

interface ParsedWindow {
  weekday: number;
  start: number;
  end: number;
}

const parseWindow = (draft: WindowDraft): ParsedWindow | null => {
  const start = minutesOf(draft.start);
  const end = minutesOf(draft.end);
  if (start === null || end === null) return null;
  return start >= MINUTES_PER_DAY || end < 1 ? null : { weekday: draft.weekday, start, end };
};

const overlaps = (a: ParsedWindow, b: ParsedWindow): boolean => a.weekday === b.weekday && a.start < b.end && b.start < a.end;

/** The first problem of each window, by index; `null` for a valid window. */
export const windowIssues = (drafts: readonly WindowDraft[]): (WindowIssue | null)[] => {
  const parsed = drafts.map(parseWindow);
  return parsed.map((window, index) => {
    if (window === null) return "invalid_time";
    if (window.start >= window.end) return "end_before_start";
    const clash = parsed.some((other, at) => at !== index && other !== null && overlaps(window, other));
    return clash ? "overlap" : null;
  });
};

export const canSaveSchedule = (drafts: readonly WindowDraft[]): boolean =>
  drafts.length <= MAX_WINDOWS && windowIssues(drafts).every((issue) => issue === null);

export const schedulePayload = (drafts: readonly WindowDraft[]): { windows: ScheduleWindow[] } | null => {
  if (!canSaveSchedule(drafts)) return null;
  return {
    windows: sortWindows(
      drafts.map((d) => ({ weekday: d.weekday, start_minute: minutesOf(d.start) as number, end_minute: minutesOf(d.end) as number })),
    ),
  };
};

export const scheduleChanged = (drafts: readonly WindowDraft[], saved: readonly ScheduleWindow[]): boolean => {
  const key = (list: readonly ScheduleWindow[]) => list.map((w) => `${w.weekday}:${w.start_minute}:${w.end_minute}`).join("|");
  const payload = schedulePayload(drafts);
  return payload === null ? true : key(payload.windows) !== key(sortWindows(saved));
};

// -- token rotation --

export const MAX_ROTATION_HOURS = 24 * 365;

/** An empty field means the Gateway default; `null` for a number that is not above 0 and below a year. */
const parseHours = (text: string): number | undefined | null => {
  const value = text.trim();
  if (value === "") return undefined;
  if (!/^\d+(\.\d+)?$/.test(value)) return null;
  const parsed = Number(value);
  return parsed > 0 && parsed < MAX_ROTATION_HOURS ? parsed : null;
};

export interface RotateForm {
  overlapHours: string;
  expiresInHours: string;
}

export const rotateValid = (form: RotateForm): boolean => parseHours(form.overlapHours) !== null && parseHours(form.expiresInHours) !== null;

/** The body of `POST .../rotate`: only the fields that were filled. `null` when a field is not a valid number of hours. */
export const rotatePayload = (form: RotateForm): { overlap_hours?: number; expires_in_hours?: number } | null => {
  const overlap = parseHours(form.overlapHours);
  const expires = parseHours(form.expiresInHours);
  if (overlap === null || expires === null) return null;
  return { ...(overlap === undefined ? {} : { overlap_hours: overlap }), ...(expires === undefined ? {} : { expires_in_hours: expires }) };
};

/** What the Panel keeps of a rotation answer: the times only. The token is never in the answer and never stored. */
export const rotationTimes = (result: RotateResult): { overlapEndsAt: string; expiresAt: string | null } => ({
  overlapEndsAt: result.overlap_ends_at,
  expiresAt: result.expires_at,
});
