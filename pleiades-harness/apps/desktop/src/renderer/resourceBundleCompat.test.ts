import { describe, expect, it } from 'vitest';
import type { ResourceBundleImportResult, ResourceBundlePreview } from '@pleiades/contracts';
import {
  managedDependenciesFromResult,
  managedPackFromPreview,
  resourceBundleBackendNeedsRestart,
} from './resourceBundleCompat';

const manifest = {
  format: 'pleiades-resource-bundle' as const,
  version: 1 as const,
  generated_at: '2026-08-09T00:00:00.000Z',
  generated_by: '',
  items: [],
};

describe('compatibilidade F9 durante rolling reload', () => {
  it('normaliza resposta de import do main antigo sem derrubar o renderer', () => {
    const legacy: ResourceBundleImportResult = {
      imported: [], skipped: [], errors: [], missing_references: [],
    };
    expect(managedDependenciesFromResult(legacy)).toEqual([]);
  });

  it('distingue main antigo de bundle v1 no protocolo atual', () => {
    const legacy: ResourceBundlePreview = { manifest, conflicts: [] };
    const current: ResourceBundlePreview = { manifest, conflicts: [], pack: null };
    expect(resourceBundleBackendNeedsRestart(legacy)).toBe(true);
    expect(resourceBundleBackendNeedsRestart(current)).toBe(false);
    expect(managedPackFromPreview(legacy)).toBeNull();
  });
});
