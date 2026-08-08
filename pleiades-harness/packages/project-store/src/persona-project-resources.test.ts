import { describe, expect, it } from 'vitest';
import { KnowledgeBundle, resolvePersonaKnowledgeBundles } from '@pleiades/contracts';
import { ProjectStore } from './index';

describe('persona em conversa de projeto — recursos', () => {
  it('materializa skills/ferramentas na sessão e restringe as wikis à seleção da persona', () => {
    const store = new ProjectStore();
    const project = store.createProject({
      name: 'Caso',
      root_path: '/tmp/caso',
      secrecy_profile: 'local_strict',
      permission_profile: 'conservative',
      git_policy: 'manual',
    });
    const selected = KnowledgeBundle.parse({
      bundle_id: 'kb_selected',
      project_id: project.project_id,
      name: 'Selecionada',
      root_path: '/tmp/caso/wiki-a',
      root_relative_path: 'wiki-a',
      registered_at: new Date().toISOString(),
    });
    const other = KnowledgeBundle.parse({
      ...selected,
      bundle_id: 'kb_other',
      name: 'Outra',
      root_path: '/tmp/caso/wiki-b',
      root_relative_path: 'wiki-b',
    });
    store.addKnowledgeBundle(selected);
    store.addKnowledgeBundle(other);
    const persona = store.savePersona({
      name: 'Especialista',
      system_prompt: 'Use os recursos associados.',
      enabled_skill_ids: ['sk_domain'],
      enabled_tool_ids: ['tool_search'],
      knowledge_bundle_ids: [selected.bundle_id],
    });

    const session = store.createSession({ project_id: project.project_id, persona_id: persona.persona_id });
    expect(session.enabled_skill_ids).toContain('sk_domain');
    expect(session.enabled_tool_ids).toContain('tool_search');
    expect(resolvePersonaKnowledgeBundles(store.listKnowledgeBundles(project.project_id), persona.knowledge_bundle_ids))
      .toEqual([selected]);
  });
});
