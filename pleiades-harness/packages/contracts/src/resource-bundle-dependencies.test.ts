import { describe, expect, it } from 'vitest';
import { Persona, resolveResourceBundleDependencies, type ResourceBundleSelection } from './index';

const EMPTY: ResourceBundleSelection = {
  persona_ids: [],
  template_ids: [],
  skill_package_ids: [],
  tool_package_ids: [],
};

function persona() {
  return Persona.parse({
    persona_id: 'psn_1',
    name: 'Assistente',
    system_prompt: 'Ajude.',
    enabled_skill_ids: ['sk_1'],
    enabled_tool_ids: ['tool_1'],
    knowledge_bundle_ids: ['kb_1'],
    created_at: '2026-08-08T00:00:00.000Z',
    updated_at: '2026-08-08T00:00:00.000Z',
  });
}

describe('resolveResourceBundleDependencies', () => {
  it('inclui automaticamente skills e ferramentas da persona', () => {
    const result = resolveResourceBundleDependencies(
      { ...EMPTY, persona_ids: ['psn_1'] },
      [persona()],
      ['sk_1'],
      ['tool_1'],
    );
    expect(result.selection.skill_package_ids).toEqual(['sk_1']);
    expect(result.selection.tool_package_ids).toEqual(['tool_1']);
    expect(result.project_knowledge_ids).toEqual(['kb_1']);
    expect(result.missing_package_ids).toEqual([]);
  });

  it('reporta dependências ausentes na máquina de origem', () => {
    const result = resolveResourceBundleDependencies(
      { ...EMPTY, persona_ids: ['psn_1'] },
      [persona()],
      [],
      [],
    );
    expect(result.missing_package_ids).toEqual(['sk_1', 'tool_1']);
  });
});
