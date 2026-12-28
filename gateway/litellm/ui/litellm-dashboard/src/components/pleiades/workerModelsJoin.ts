export interface InstalledModelInput {
  model: string;
  size_bytes?: number | null;
}

export interface AllocatedModelInput {
  model: string;
}

export interface AnnouncedModelInput {
  model: string;
  runtime?: string | null;
  loaded?: boolean | null;
  max_concurrency?: number | null;
  fit_status?: string | null;
  fit_reason?: string | null;
  required_vram_gb?: number | null;
  usable_vram_gb?: number | null;
  gpu_residency?: number | null;
  fit_checked_at?: string | null;
}

export interface JoinedModelRow {
  model: string;
  installed: boolean;
  allocated: boolean;
  announced: boolean;
  size_bytes: number | null;
  runtime: string | null;
  loaded: boolean | null;
  max_concurrency: number | null;
  fit_status: string | null;
  fit_reason: string | null;
  required_vram_gb: number | null;
  usable_vram_gb: number | null;
  gpu_residency: number | null;
  fit_checked_at: string | null;
}

function compareNames(a: string, b: string): number {
  const lowerA = a.toLowerCase();
  const lowerB = b.toLowerCase();
  if (lowerA !== lowerB) return lowerA < lowerB ? -1 : 1;
  if (a === b) return 0;
  return a < b ? -1 : 1;
}

function compareRuntimes(a: AnnouncedModelInput, b: AnnouncedModelInput): number {
  const runtimeA = a.runtime ?? "";
  const runtimeB = b.runtime ?? "";
  if (runtimeA === runtimeB) return 0;
  return runtimeA < runtimeB ? -1 : 1;
}

export function joinWorkerModels(
  installed: readonly InstalledModelInput[],
  allocated: readonly AllocatedModelInput[],
  announced: readonly AnnouncedModelInput[],
): JoinedModelRow[] {
  const installedByName = new Map<string, InstalledModelInput>();
  for (const row of installed) {
    if (!installedByName.has(row.model)) installedByName.set(row.model, row);
  }
  const allocatedNames = new Set(allocated.map((row) => row.model));
  const announcedByName = new Map<string, AnnouncedModelInput>();
  for (const row of [...announced].sort(compareRuntimes)) {
    if (!announcedByName.has(row.model)) announcedByName.set(row.model, row);
  }
  const names = new Set<string>([...installedByName.keys(), ...allocatedNames, ...announcedByName.keys()]);
  return [...names].sort(compareNames).map((model) => {
    const inst = installedByName.get(model);
    const ann = announcedByName.get(model);
    return {
      model,
      installed: inst !== undefined,
      allocated: allocatedNames.has(model),
      announced: ann !== undefined,
      size_bytes: inst?.size_bytes ?? null,
      runtime: ann?.runtime ?? null,
      loaded: ann?.loaded ?? null,
      max_concurrency: ann?.max_concurrency ?? null,
      fit_status: ann?.fit_status ?? null,
      fit_reason: ann?.fit_reason ?? null,
      required_vram_gb: ann?.required_vram_gb ?? null,
      usable_vram_gb: ann?.usable_vram_gb ?? null,
      gpu_residency: ann?.gpu_residency ?? null,
      fit_checked_at: ann?.fit_checked_at ?? null,
    };
  });
}
