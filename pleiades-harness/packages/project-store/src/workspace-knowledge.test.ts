/**
 * F19 Fase 2a — conhecimento de nível Workspace (§§3, 4 e 7 da spec da Fase 2).
 *
 * O que esta fase entrega no store: um bundle pode ter o Workspace como dono em vez de um
 * projeto, e a partir daí ele segue o ciclo de vida do ambiente — isolado do ambiente
 * vizinho, copiado no duplicar, destruído no excluir.
 *
 * Como nos testes da Fase 1c, o único ponto simulado é `$HOME`: o `~/.pleiades` real nunca é
 * tocado. Ver a lição do §17 da Fase 1 — `dataDir()` resolve `$HOME` a cada chamada, e um
 * store de vida longa precisa derivar tudo do `dataRoot` fixado na construção.
 */
import { existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { KnowledgeBundle, WORKSPACE_DEFAULT_ID, knowledgeBundleOwner } from '@pleiades/contracts';
import { JsonStore, workspaceKnowledgeDir } from './json-store';

const roots: string[] = [];
const ORIGINAL_HOME = process.env.HOME;

function tempDir(prefix: string): string {
  const dir = mkdtempSync(join(tmpdir(), prefix));
  roots.push(dir);
  return dir;
}

let home: string;
let dataDir: string;

function newStore(): JsonStore {
  process.env.HOME = home;
  const store = new JsonStore();
  process.env.HOME = ORIGINAL_HOME;
  return store;
}

beforeEach(() => {
  home = tempDir('pleiades-home-');
  dataDir = join(home, '.pleiades');
});

afterEach(() => {
  process.env.HOME = ORIGINAL_HOME;
  for (const dir of roots.splice(0)) rmSync(dir, { recursive: true, force: true });
});

const knowledgeOf = (workspaceId: string): string => join(dataDir, 'workspaces', workspaceId, 'knowledge');

/**
 * Registra uma wiki de Workspace no store e cria a pasta com um sumário — o backend faz as
 * duas coisas (`registerKnowledgeBundle`); aqui interessa só o efeito sobre o store.
 */
function addWorkspaceWiki(store: JsonStore, workspaceId: string, slug: string, id = `kb_${slug}`): void {
  const root = join(workspaceKnowledgeDir(workspaceId, dataDir), slug);
  mkdirSync(root, { recursive: true });
  writeFileSync(join(root, 'index.md'), `# ${slug}\n`, 'utf8');
  store.addKnowledgeBundle(
    KnowledgeBundle.parse({
      bundle_id: id,
      project_id: null,
      workspace_id: workspaceId,
      name: slug,
      root_path: root,
      root_relative_path: slug,
      entry_file: 'index.md',
      doc_count: 1,
      registered_at: new Date().toISOString(),
    }),
  );
}

describe('F19 Fase 2 §4 — invariante de dono', () => {
  it('resolve projeto ou workspace, e recusa órfão e bicéfalo', () => {
    const base = { bundle_id: 'kb_1', project_id: null as string | null, workspace_id: null as string | null };
    expect(knowledgeBundleOwner({ ...base, project_id: 'prj_1' })).toEqual({ kind: 'project', project_id: 'prj_1' });
    expect(knowledgeBundleOwner({ ...base, workspace_id: 'ws_1' })).toEqual({ kind: 'workspace', workspace_id: 'ws_1' });
    // Sem dono não há raiz de disco: seguir adiante resolveria caminho contra a raiz errada.
    expect(() => knowledgeBundleOwner(base)).toThrow(/não tem dono/);
    expect(() => knowledgeBundleOwner({ ...base, project_id: 'prj_1', workspace_id: 'ws_1' })).toThrow(/exatamente um/);
  });

  it('preenche workspace_id nulo por default, preservando bundles da Fase 1', () => {
    // A migração desta fase é NENHUMA (§8): todo bundle existente ganha `null` pelo default.
    const legacy = KnowledgeBundle.parse({
      bundle_id: 'kb_legado',
      project_id: 'prj_1',
      name: 'Wiki do caso',
      root_path: '/casos/alfa/docs/wiki',
      root_relative_path: 'docs/wiki',
      registered_at: new Date().toISOString(),
    });
    expect(legacy.workspace_id).toBeNull();
    expect(knowledgeBundleOwner(legacy).kind).toBe('project');
  });
});

describe('F19 Fase 2 §3 — a wiki mora na raiz do Workspace', () => {
  it('fica ao lado de skills/ e tools/, no mesmo diretório do ambiente', () => {
    expect(workspaceKnowledgeDir('ws_x', '/base')).toBe(join('/base', 'workspaces', 'ws_x', 'knowledge'));
  });
});

describe('F19 Fase 2 §7 — ciclo de vida', () => {
  it('isola: a wiki do ambiente não aparece no ambiente vizinho', () => {
    const store = newStore();
    const bravo = store.createWorkspace({ name: 'Bravo' });

    addWorkspaceWiki(store, WORKSPACE_DEFAULT_ID, 'taxonomia-ioc');
    expect(store.listWorkspaceKnowledgeBundles().map((b) => b.name)).toEqual(['taxonomia-ioc']);

    store.setActiveWorkspace(bravo.workspace_id);
    expect(store.listWorkspaceKnowledgeBundles()).toEqual([]);
  });

  it('não se mistura com as wikis de projeto', () => {
    const store = newStore();
    const project = store.createProject({
      name: 'Alfa',
      root_path: tempDir('pleiades-prj-'),
      secrecy_profile: 'local_strict',
      permission_profile: 'conservative',
      git_policy: 'manual',
    });
    store.addKnowledgeBundle(
      KnowledgeBundle.parse({
        bundle_id: 'kb_projeto',
        project_id: project.project_id,
        name: 'Wiki do caso',
        root_path: join(project.root_path, 'docs'),
        root_relative_path: 'docs',
        registered_at: new Date().toISOString(),
      }),
    );
    addWorkspaceWiki(store, WORKSPACE_DEFAULT_ID, 'procedimentos');

    // Cada lista devolve só o seu nível — é o que garante que a UI e o turno saibam a origem.
    expect(store.listKnowledgeBundles(project.project_id).map((b) => b.name)).toEqual(['Wiki do caso']);
    expect(store.listWorkspaceKnowledgeBundles().map((b) => b.name)).toEqual(['procedimentos']);
  });

  it('duplicar copia as páginas e dá identidade nova ao registro', () => {
    const store = newStore();
    addWorkspaceWiki(store, WORKSPACE_DEFAULT_ID, 'glossario');

    const copia = store.duplicateWorkspace(WORKSPACE_DEFAULT_ID, { name: 'Cópia' });
    store.setActiveWorkspace(copia.workspace_id);

    const bundles = store.listWorkspaceKnowledgeBundles();
    expect(bundles).toHaveLength(1);
    // Identidade nova (mesma regra da Fase 1d para personas e prompts): reaproveitar o id
    // ligaria as duas cópias, e editar num ambiente mudaria o outro.
    expect(bundles[0]!.bundle_id).not.toBe('kb_glossario');
    expect(bundles[0]!.workspace_id).toBe(copia.workspace_id);
    // E o `root_path` aponta para a pasta do ambiente novo, não para a da origem.
    expect(bundles[0]!.root_path).toBe(join(knowledgeOf(copia.workspace_id), 'glossario'));
    expect(existsSync(join(knowledgeOf(copia.workspace_id), 'glossario', 'index.md'))).toBe(true);
  });

  it('a vistoria de exclusão conta as wikis do ambiente', () => {
    const store = newStore();
    const bravo = store.createWorkspace({ name: 'Bravo' });
    store.setActiveWorkspace(bravo.workspace_id);
    addWorkspaceWiki(store, bravo.workspace_id, 'ioc');
    addWorkspaceWiki(store, bravo.workspace_id, 'cadeia-custodia');
    store.setActiveWorkspace(WORKSPACE_DEFAULT_ID);

    expect(store.inspectWorkspaceDeletion(bravo.workspace_id).knowledge_bundles).toBe(2);
  });

  it('excluir apaga registro e pasta — o único conteúdo de usuário que a exclusão destrói', () => {
    const store = newStore();
    const bravo = store.createWorkspace({ name: 'Bravo' });
    store.setActiveWorkspace(bravo.workspace_id);
    addWorkspaceWiki(store, bravo.workspace_id, 'ioc');
    store.setActiveWorkspace(WORKSPACE_DEFAULT_ID);

    expect(existsSync(join(knowledgeOf(bravo.workspace_id), 'ioc', 'index.md'))).toBe(true);
    store.deleteWorkspace(bravo.workspace_id);

    expect(existsSync(knowledgeOf(bravo.workspace_id))).toBe(false);
    store.setActiveWorkspace(WORKSPACE_DEFAULT_ID);
    expect(store.listWorkspaceKnowledgeBundles()).toEqual([]);
    // E o registro não sobrevive escondido: um bundle órfão voltaria a aparecer se o id do
    // Workspace fosse reciclado, que é o tipo de fantasma que o §17 da Fase 1 pegou.
    expect(store.getKnowledgeBundle('kb_ioc')).toBeUndefined();
  });

  it('excluir um Workspace não toca nas wikis do vizinho', () => {
    const store = newStore();
    const bravo = store.createWorkspace({ name: 'Bravo' });
    addWorkspaceWiki(store, WORKSPACE_DEFAULT_ID, 'fica');
    store.setActiveWorkspace(bravo.workspace_id);
    addWorkspaceWiki(store, bravo.workspace_id, 'some');
    store.setActiveWorkspace(WORKSPACE_DEFAULT_ID);

    store.deleteWorkspace(bravo.workspace_id);

    expect(store.listWorkspaceKnowledgeBundles().map((b) => b.name)).toEqual(['fica']);
    expect(existsSync(join(knowledgeOf(WORKSPACE_DEFAULT_ID), 'fica', 'index.md'))).toBe(true);
  });
});
