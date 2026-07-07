import { describe, expect, it } from 'vitest';
import { SYSTEM_TOOL_IDS } from '@pleiades/contracts';
import { systemToolRegistryEntries } from './system-tools';
import { ProjectStore } from './index';

describe('systemToolRegistryEntries', () => {
  const entries = systemToolRegistryEntries('/path/to/node', '/data-tools');

  it('gera uma entrada por ferramenta do sistema com command [node, script]', () => {
    expect(entries).toHaveLength(SYSTEM_TOOL_IDS.length);
    for (const e of entries) {
      expect(e.execution.command[0]).toBe('/path/to/node');
      expect(e.execution.command[1]).toMatch(/^\/data-tools\/.+\.mjs$/);
      expect(e.execution.kind).toBe('subprocess');
    }
  });

  it('cobre exatamente os SYSTEM_TOOL_IDS', () => {
    expect(new Set(entries.map((e) => e.tool_package_id))).toEqual(new Set(SYSTEM_TOOL_IDS));
  });
});

describe('ProjectStore — personas de sistema (F4)', () => {
  it('semeia "Analista de Dados" (local_strict) com origin system e as ferramentas', () => {
    const store = new ProjectStore();
    const analista = store.listPersonas().find((p) => p.persona_id === 'psn_system_analista');
    expect(analista?.origin).toBe('system');
    expect(analista?.secrecy_ceiling).toBe('local_strict');
    expect(analista?.enabled_tool_ids).toEqual(expect.arrayContaining([...SYSTEM_TOOL_IDS]));
  });

  it('semeia "Analista de Dados Públicos" com teto que permite nuvem (pi_subscriptions_allowed)', () => {
    const store = new ProjectStore();
    const publicos = store.listPersonas().find((p) => p.persona_id === 'psn_system_analista_publicos');
    expect(publicos?.origin).toBe('system');
    expect(publicos?.secrecy_ceiling).toBe('pi_subscriptions_allowed');
    expect(publicos?.enabled_tool_ids).toEqual(expect.arrayContaining([...SYSTEM_TOOL_IDS]));
  });
});

describe('ProjectStore — fontes de dados (F4)', () => {
  const source = (projectId: string, relativePath: string, viewName: string) => ({
    source_id: `src_${viewName}`,
    project_id: projectId,
    relative_path: relativePath,
    format: 'csv' as const,
    view_name: viewName,
    registered_at: new Date().toISOString(),
    last_refreshed_at: null,
    row_count: null,
  });

  it('adiciona (auto-registro), atualiza por source_id e lista uma fonte', () => {
    const store = new ProjectStore();
    const created = store.addDataSource(source('proj_marola', 'dados/novo.csv', 'novo'));
    expect(store.listDataSources('proj_marola').some((d) => d.source_id === created.source_id)).toBe(true);

    const updated = store.addDataSource({ ...created, row_count: 42 });
    expect(updated.row_count).toBe(42);
    expect(store.listDataSources('proj_marola').filter((d) => d.source_id === created.source_id)).toHaveLength(1);
  });

  it('isola fontes por projeto', () => {
    const store = new ProjectStore();
    store.addDataSource(source('proj_a', 'x.csv', 'x'));
    expect(store.listDataSources('proj_b')).toHaveLength(0);
  });
});
