/**
 * F19 Fase 1d — operações de Workspace (§8, critérios do §12.4 e §12.5).
 *
 * Cobre o que destrói e o que é irreversível: a cascata de exclusão, o arquivamento (que
 * NÃO destrói), a duplicação (que copia ferramental e não trabalho) e a integridade de
 * identidade que impede a importação de projeto de duplicar um `project_id`.
 */
import { existsSync, mkdtempSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { WORKSPACE_DEFAULT_ID } from '@pleiades/contracts';
import { JsonStore, workspaceResourcesDir } from './json-store';

const roots: string[] = [];
const ORIGINAL_HOME = process.env.HOME;

function tempDir(prefix: string): string {
  const dir = mkdtempSync(join(tmpdir(), prefix));
  roots.push(dir);
  return dir;
}

function sourceSkill(name: string, version = '1.0.0'): string {
  const dir = join(tempDir('pleiades-src-'), name);
  mkdirSync(dir, { recursive: true });
  writeFileSync(join(dir, 'SKILL.md'), `---\nname: ${name}\nversion: ${version}\n---\n\nCorpo.\n`, 'utf8');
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

const newProject = (store: JsonStore, name: string) =>
  store.createProject({
    name,
    root_path: join(tmpdir(), name),
    secrecy_profile: 'local_strict',
    permission_profile: 'conservative',
    git_policy: 'manual',
  });

/** Workspace Bravo povoado, com o Default ativo ao final. */
function populated(store: JsonStore) {
  const b = store.createWorkspace({ name: 'Bravo' });
  store.setActiveWorkspace(b.workspace_id);
  const project = newProject(store, 'caso-b');
  const session = store.createSession({ project_id: project.project_id });
  const avulsa = store.createSession({ title: 'Avulsa B' });
  const persona = store.savePersona({ name: 'Persona B', system_prompt: 'b' });
  const template = store.savePromptTemplate({ title: 'Template B', body: 'b' });
  store.installSkillPackage({ kind: 'folder', location: sourceSkill('so-em-b') });
  store.setActiveWorkspace(WORKSPACE_DEFAULT_ID);
  return { b, project, session, avulsa, persona, template };
}

describe('F19 §8 — operações de Workspace', () => {
  /* ── vistoria: não escreve nada ───────────────────────────────────────────── */

  it('conta o que será removido e o que sobrevive, sem gravar', () => {
    const store = newStore();
    const { b, project } = populated(store);

    const check = store.inspectWorkspaceDeletion(b.workspace_id);

    expect(check).toMatchObject({ name: 'Bravo', projects: 1, sessions: 2, skill_packages: 1 });
    // O diálogo precisa poder afirmar que a pasta do projeto continua no disco.
    expect(check.untouched_root_paths).toEqual([project.root_path]);
    // Vistoria não escreve: o Workspace e seus recursos continuam inteiros.
    expect(store.listWorkspaces().map((w) => w.workspace_id)).toContain(b.workspace_id);
    expect(existsSync(workspaceResourcesDir(b.workspace_id, dataDir))).toBe(true);
  });

  /* ── exclusão ─────────────────────────────────────────────────────────────── */

  it('exclui em cascata projetos, conversas, recursos locais e o diretório de skills', () => {
    const store = newStore();
    const { b, session, persona, template } = populated(store);

    store.deleteWorkspace(b.workspace_id);

    expect(store.listWorkspaces().map((w) => w.workspace_id)).not.toContain(b.workspace_id);
    expect(store.findSessionAnyWorkspace(session.session_id)).toBeUndefined();
    expect(store.findPersonaAnyWorkspace(persona.persona_id)).toBeUndefined();
    expect(store.findPromptTemplateAnyWorkspace(template.template_id)).toBeUndefined();
    // Skills do ambiente somem de verdade — é o outro lado da instalação física (§7.1).
    expect(existsSync(workspaceResourcesDir(b.workspace_id, dataDir))).toBe(false);
  });

  it('não cascateia a auditoria — a trilha sobrevive ao que ela audita', () => {
    const store = newStore();
    const { b } = populated(store);
    const antes = store.listAuditEvents().length;

    store.deleteWorkspace(b.workspace_id);

    // Os eventos do Workspace excluído continuam gravados (o log é global e append-only), e
    // o próprio `workspace.delete` entra nele.
    expect(store.listAuditEvents().some((e) => e.kind === 'workspace.delete')).toBe(true);
    expect(antes).toBeGreaterThan(0);
  });

  it('não toca em recursos de outro Workspace', () => {
    const store = newStore();
    store.installSkillPackage({ kind: 'folder', location: sourceSkill('so-no-default') });
    const { b } = populated(store);

    store.deleteWorkspace(b.workspace_id);

    expect(store.listSkillPackages().map((p) => p.name)).toEqual(['so-no-default']);
  });

  it('recusa excluir o Default e o Workspace ativo', () => {
    const store = newStore();
    const b = store.createWorkspace({ name: 'Bravo' });

    expect(() => store.deleteWorkspace(WORKSPACE_DEFAULT_ID)).toThrow(/Default não pode ser excluído/i);

    store.setActiveWorkspace(b.workspace_id);
    // Excluir o ativo deixaria o app dentro de um ambiente que não existe mais.
    expect(() => store.deleteWorkspace(b.workspace_id)).toThrow(/está ativo/i);
  });

  /* ── arquivamento: reversível, não destrói ────────────────────────────────── */

  it('arquiva sem destruir e devolve tudo ao desarquivar', () => {
    const store = newStore();
    const { b, project } = populated(store);

    store.setWorkspaceArchived(b.workspace_id, true);
    expect(store.listWorkspaces().map((w) => w.workspace_id)).not.toContain(b.workspace_id);
    expect(store.listWorkspaces(true).map((w) => w.workspace_id)).toContain(b.workspace_id);
    // Nada foi apagado — só saiu de vista.
    expect(store.findProjectAnyWorkspace(project.project_id)).toBeTruthy();
    expect(existsSync(workspaceResourcesDir(b.workspace_id, dataDir))).toBe(true);

    store.setWorkspaceArchived(b.workspace_id, false);
    store.setActiveWorkspace(b.workspace_id);
    expect(store.listProjects().map((p) => p.project_id)).toEqual([project.project_id]);
    expect(store.listSkillPackages().map((p) => p.name)).toEqual(['so-em-b']);
  });

  it('recusa arquivar o Default e o Workspace ativo', () => {
    const store = newStore();
    const b = store.createWorkspace({ name: 'Bravo' });

    expect(() => store.setWorkspaceArchived(WORKSPACE_DEFAULT_ID, true)).toThrow(/Default não pode ser arquivado/i);

    store.setActiveWorkspace(b.workspace_id);
    expect(() => store.setWorkspaceArchived(b.workspace_id, true)).toThrow(/está ativo/i);
  });

  /* ── edição ───────────────────────────────────────────────────────────────── */

  it('renomeia regerando o slug, e recusa nome vazio', () => {
    const store = newStore();
    const b = store.createWorkspace({ name: 'Bravo' });

    const renamed = store.updateWorkspace(b.workspace_id, { name: 'Perícia de Local e Plantão' });

    expect(renamed.name).toBe('Perícia de Local e Plantão');
    expect(renamed.slug).toBe('pericia-de-local-e-plantao');
    expect(() => store.updateWorkspace(b.workspace_id, { name: '  ' })).toThrow(/Informe um nome/i);
  });

  it('ignora no patch os campos com caminho próprio', () => {
    // `builtin` e `archived` têm invariantes (Default indestrutível, ativo não arquivável);
    // deixá-los passar por um patch genérico contornaria as duas.
    const store = newStore();
    const b = store.createWorkspace({ name: 'Bravo' });

    const patched = store.updateWorkspace(b.workspace_id, {
      builtin: true,
      archived: true,
      workspace_id: 'outro',
    } as never);

    expect(patched.builtin).toBe(false);
    expect(patched.archived).toBe(false);
    expect(patched.workspace_id).toBe(b.workspace_id);
  });

  /* ── duplicação: copia ferramental, não trabalho ──────────────────────────── */

  it('duplica configuração e recursos locais, sem projetos nem conversas', () => {
    const store = newStore();
    const { b, project, persona, template } = populated(store);

    const copy = store.duplicateWorkspace(b.workspace_id, { name: 'Bravo (cópia)' });
    store.setActiveWorkspace(copy.workspace_id);

    // Ferramental: veio.
    expect(store.listPersonas().map((p) => p.name)).toContain(persona.name);
    expect(store.listPromptTemplates().map((t) => t.title)).toContain(template.title);
    expect(store.listSkillPackages().map((p) => p.name)).toEqual(['so-em-b']);
    // Trabalho: não veio.
    expect(store.listProjects()).toEqual([]);
    expect(store.listSessions()).toEqual([]);

    // E a origem continua intacta.
    store.setActiveWorkspace(b.workspace_id);
    expect(store.listProjects().map((p) => p.project_id)).toEqual([project.project_id]);
  });

  it('dá identidade nova aos recursos copiados', () => {
    // Reaproveitar o id ligaria as duas cópias: editar num ambiente mudaria o outro.
    const store = newStore();
    const { b, persona } = populated(store);

    const copy = store.duplicateWorkspace(b.workspace_id, { name: 'Bravo (cópia)' });
    store.setActiveWorkspace(copy.workspace_id);

    const copied = store.listPersonas().find((p) => p.name === persona.name)!;
    expect(copied.persona_id).not.toBe(persona.persona_id);
    expect(copied.workspace_id).toBe(copy.workspace_id);
  });

  it('duplica com skills independentes da origem', () => {
    const store = newStore();
    const { b } = populated(store);
    const copy = store.duplicateWorkspace(b.workspace_id, { name: 'Bravo (cópia)' });

    store.setActiveWorkspace(copy.workspace_id);
    store.removeSkillPackage(store.listSkillPackages()[0]!.skill_package_id);

    store.setActiveWorkspace(b.workspace_id);
    expect(store.listSkillPackages().map((p) => p.name)).toEqual(['so-em-b']);
  });

  it('recusa duplicar origem inexistente', () => {
    expect(() => newStore().duplicateWorkspace('nao-existe', { name: 'X' })).toThrow(/origem não encontrado/i);
  });

  /* ── §13.1.1 — identidade entre Workspaces ────────────────────────────────── */

  it('enxerga por identidade um projeto de outro Workspace, mesmo com o filtro ativo', () => {
    // É o que impede `importProjectBundle` de concluir "é novo" e adotar um `project_id`
    // que já existe em outro ambiente — dois registros com o mesmo id, referenciados por
    // sessões, rotinas, fontes de dados, wikis, execuções e auditoria.
    const store = newStore();
    const { project } = populated(store);

    expect(store.getProject(project.project_id)).toBeUndefined();
    expect(store.findProjectAnyWorkspace(project.project_id)?.project_id).toBe(project.project_id);
  });

  it('mantém ids de recurso do usuário únicos na instalação após duplicar', () => {
    const store = newStore();
    const { b } = populated(store);
    const copy = store.duplicateWorkspace(b.workspace_id, { name: 'Bravo (cópia)' });

    const userPersonaIds = [b.workspace_id, copy.workspace_id].flatMap((ws) => {
      store.setActiveWorkspace(ws);
      return store.listPersonas().filter((p) => p.origin !== 'system').map((p) => p.persona_id);
    });

    expect(userPersonaIds).toHaveLength(2);
    expect(new Set(userPersonaIds).size).toBe(2);
  });

  it('deixa a persona de sistema com o MESMO id nos dois — ela é uma só', () => {
    // `workspace_id: null` significa "vale em todos" (§3.4). Ver o mesmo id nos dois
    // ambientes é o comportamento correto, e não uma violação da unicidade acima.
    const store = newStore();
    const { b } = populated(store);
    const copy = store.duplicateWorkspace(b.workspace_id, { name: 'Bravo (cópia)' });

    const systemIds = [b.workspace_id, copy.workspace_id].map((ws) => {
      store.setActiveWorkspace(ws);
      return store.listPersonas().filter((p) => p.origin === 'system').map((p) => p.persona_id).sort().join(',');
    });

    expect(systemIds[0]).toBe(systemIds[1]);
    expect(systemIds[0]!.length).toBeGreaterThan(0);
  });
});
