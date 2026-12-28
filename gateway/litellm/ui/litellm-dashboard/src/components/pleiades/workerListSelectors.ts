export type StateFilter = "all" | "online" | "offline" | "paused" | "revoked";
export type OwnershipFilter = "all" | "shared" | "personal";
export type SortKey = "status" | "name" | "heartbeat" | "vram";
export type SortOrder = "asc" | "desc";

export interface WorkerListRow {
  id: string;
  name: string;
  state: string;
  owner_label: string | null;
  models: readonly string[];
  outdated: boolean;
  last_heartbeat_at: string | null;
  vram_total_gb: number;
  paused: boolean;
}

export interface WorkerListQuery {
  search: string;
  state: StateFilter;
  ownership: OwnershipFilter;
  outdatedOnly: boolean;
  sort: SortKey;
  order?: SortOrder;
}

export const DEFAULT_QUERY: WorkerListQuery = {
  search: "",
  state: "all",
  ownership: "all",
  outdatedOnly: false,
  sort: "status",
};

export const STATE_FILTERS: readonly StateFilter[] = ["all", "online", "offline", "paused", "revoked"];
export const OWNERSHIP_FILTERS: readonly OwnershipFilter[] = ["all", "shared", "personal"];
export const SORT_KEYS: readonly SortKey[] = ["status", "name", "heartbeat", "vram"];

export function isOnline(row: WorkerListRow): boolean {
  return row.state === "online" || row.state === "paused";
}

export function defaultOrder(sort: SortKey): SortOrder {
  return sort === "heartbeat" || sort === "vram" ? "desc" : "asc";
}

function matchesState(row: WorkerListRow, filter: StateFilter): boolean {
  switch (filter) {
    case "all":
      return true;
    case "online":
      return isOnline(row) && !row.paused;
    case "offline":
      return row.state === "offline";
    case "paused":
      return row.paused && row.state !== "revoked";
    case "revoked":
      return row.state === "revoked";
  }
}

function matchesOwnership(row: WorkerListRow, filter: OwnershipFilter): boolean {
  if (filter === "all") return true;
  return filter === "personal" ? row.owner_label !== null : row.owner_label === null;
}

function matchesSearch(row: WorkerListRow, search: string): boolean {
  const needle = search.trim().toLowerCase();
  if (needle === "") return true;
  const haystacks = [row.name, row.owner_label ?? "", ...row.models];
  return haystacks.some((text) => text.toLowerCase().includes(needle));
}

function compareText(a: string, b: string): number {
  if (a === b) return 0;
  return a < b ? -1 : 1;
}

function compareNumber(a: number, b: number): number {
  if (a === b) return 0;
  return a < b ? -1 : 1;
}

function heartbeatTime(row: WorkerListRow): number {
  if (row.last_heartbeat_at === null) return Number.NEGATIVE_INFINITY;
  const time = Date.parse(row.last_heartbeat_at);
  return Number.isNaN(time) ? Number.NEGATIVE_INFINITY : time;
}

function compareByName(a: WorkerListRow, b: WorkerListRow): number {
  return compareText(a.name.toLowerCase(), b.name.toLowerCase()) || compareText(a.name, b.name);
}

function compareOnlineFirst(a: WorkerListRow, b: WorkerListRow): number {
  return Number(isOnline(b)) - Number(isOnline(a));
}

export function compareRows(sort: SortKey, order: SortOrder): (a: WorkerListRow, b: WorkerListRow) => number {
  const sign = order === "asc" ? 1 : -1;
  return (a, b) => {
    let primary = 0;
    if (sort === "status") return compareOnlineFirst(a, b) || compareByName(a, b) * sign || compareText(a.id, b.id);
    if (sort === "name") primary = compareByName(a, b) * sign;
    if (sort === "heartbeat") primary = compareNumber(heartbeatTime(a), heartbeatTime(b)) * sign;
    if (sort === "vram") primary = compareNumber(a.vram_total_gb, b.vram_total_gb) * sign;
    return primary || compareOnlineFirst(a, b) || compareByName(a, b) || compareText(a.id, b.id);
  };
}

export function selectWorkers(rows: readonly WorkerListRow[], query: WorkerListQuery): WorkerListRow[] {
  const order = query.order ?? defaultOrder(query.sort);
  return rows
    .filter(
      (row) =>
        matchesState(row, query.state) &&
        matchesOwnership(row, query.ownership) &&
        (!query.outdatedOnly || row.outdated) &&
        matchesSearch(row, query.search),
    )
    .sort(compareRows(query.sort, order));
}

export function hasActiveFilters(query: WorkerListQuery): boolean {
  return query.search.trim() !== "" || query.state !== "all" || query.ownership !== "all" || query.outdatedOnly;
}
