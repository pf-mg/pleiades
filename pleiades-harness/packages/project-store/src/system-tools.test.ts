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
  it('registra, lista, atualiza e remove uma fonte', () => {
    const store = new ProjectStore();
    const created = store.registerDataSource('proj_marola', 'dados/novo.csv');
    expect(created.view_name).toBe('novo');
    expect(store.listDataSources('proj_marola').some((d) => d.source_id === created.source_id)).toBe(true);

    const refreshed = store.refreshDataSource(created.source_id);
    expect(refreshed.source_id).toBe(created.source_id);

    store.removeDataSource(created.source_id);
    expect(store.listDataSources('proj_marola').some((d) => d.source_id === created.source_id)).toBe(false);
  });

  it('isola fontes por projeto', () => {
    const store = new ProjectStore();
    store.registerDataSource('proj_a', 'x.csv');
    expect(store.listDataSources('proj_b')).toHaveLength(0);
  });
});
