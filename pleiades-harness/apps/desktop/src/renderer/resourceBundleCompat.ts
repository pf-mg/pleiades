import type {
  ManagedDependencyInstallResult,
  ManagedPackPreview,
  ResourceBundleImportResult,
  ResourceBundlePreview,
} from '@pleiades/contracts';

/** Normalização do protocolo IPC durante rolling reload renderer ↔ main no modo dev. */
export function managedPackFromPreview(preview: ResourceBundlePreview): ManagedPackPreview | null {
  return preview.pack ?? null;
}

export function managedDependenciesFromResult(
  result: ResourceBundleImportResult,
): ManagedDependencyInstallResult[] {
  return result.managed_dependencies ?? [];
}

/** `pack` ausente distingue processo main antigo de um bundle v1 (`pack: null`). */
export function resourceBundleBackendNeedsRestart(preview: ResourceBundlePreview): boolean {
  return !Object.prototype.hasOwnProperty.call(preview, 'pack');
}
