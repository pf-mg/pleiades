/**
 * F19 Fase 1b — isolamento por Workspace (docs/feature-f19-workspaces.md §6, §12.2).
 *
 * Estes testes exercitam o STORE, não a UI, e é esse o ponto (§6.1): o renderer não é o
 * único consumidor. O backend do main resolve aqui o que o agente vai enxergar antes de
 * spawnar o Pi — um filtro só na interface deixaria a tela certa e o agente com o Workspace
 * inteiro, falha invisível em teste manual.
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { WORKSPACE_DEFAULT_ID } from '@pleiades/contracts';
import { JsonStore } from './json-store';

describe('F19 §6 — isolamento por Workspace', () => {
  let tmp: string;
  const previous = process.env.PLEIADES_DATA_DIR;

  beforeEach(() => {
    tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'pleiades-iso-'));
    process.env.PLEIADES_DATA_DIR = tmp;
  });

  afterEach(() => {
    if (previous === undefined) delete process.env.PLEIADES_DATA_DIR;
    else process.env.PLEIADES_DATA_DIR = previous;
    fs.rmSync(tmp, { recursive: true, force: true });
  });

  const newProject = (store: JsonStore, name: string) =>
    store.createProject({
      name,
      root_path: `/tmp/${name}`,
      secrecy_profile: 'local_strict',
      permission_profile: 'conservative',
      git_policy: 'manual',
    });

  /**
   * Monta dois ambientes povoados e deixa A ativo. `a`/`b` guardam o que foi criado em cada,
   * para os testes perguntarem "o de B aparece?" sem repetir a montagem.
   */
  function twoWorkspaces() {
    const store = new JsonStore();
    const b = store.createWorkspace({ name: 'Bravo' });

    // A = Default (ativo por padrão)
    const projectA = newProject(store, 'alfa');
    const sessionA = store.createSession({ project_id: projectA.project_id });
    const avulsaA = store.createSession({ title: 'Avulsa A' });
    const personaA = store.savePersona({ name: 'Persona A', system_prompt: 'a' });
    const templateA = store.savePromptTemplate({ title: 'Template A', body: 'a' });

    store.setActiveWorkspace(b.workspace_id);
    const projectB = newProject(store, 'bravo');
    const sessionB = store.createSession({ project_id: projectB.project_id });
    const avulsaB = store.createSession({ title: 'Avulsa B' });
    const personaB = store.savePersona({ name: 'Persona B', system_prompt: 'b' });
    const templateB = store.savePromptTemplate({ title: 'Template B', body: 'b' });

    store.setActiveWorkspace(WORKSPACE_DEFAULT_ID);
    return {
      store,
      b,
      a: { projectA, sessionA, avulsaA, personaA, templateA },
      bravo: { projectB, sessionB, avulsaB, personaB, templateB },
    };
  }

  /* ── §12.2.1 — listagens ──────────────────────────────────────────────────── */

  it('não lista projetos, conversas, personas nem prompts do outro Workspace', () => {
    const { store, a, bravo } = twoWorkspaces();

    expect(store.listProjects().map((p) => p.project_id)).toEqual([a.projectA.project_id]);
    expect(store.listSessions().map((s) => s.session_id).sort()).toEqual(
      [a.sessionA.session_id, a.avulsaA.session_id].sort(),
    );
    expect(store.listPersonas().map((p) => p.persona_id)).toContain(a.personaA.persona_id);
    expect(store.listPersonas().map((p) => p.persona_id)).not.toContain(bravo.personaB.persona_id);
    expect(store.listPromptTemplates().map((t) => t.template_id)).toEqual([a.templateA.template_id]);
  });

  it('leva a conversa avulsa junto — ela pertence ao Workspace como qualquer outra', () => {
    const { store, bravo } = twoWorkspaces();

    expect(store.listSessions().map((s) => s.session_id)).not.toContain(bravo.avulsaB.session_id);
  });

  it('mantém as personas de sistema visíveis nos dois Workspaces', () => {
    const { store, b } = twoWorkspaces();

    const inA = store.listPersonas().filter((p) => p.origin === 'system').map((p) => p.persona_id);
    store.setActiveWorkspace(b.workspace_id);
    const inB = store.listPersonas().filter((p) => p.origin === 'system').map((p) => p.persona_id);

    expect(inA.length).toBeGreaterThan(0);
    expect(inB).toEqual(inA);
  });

  /* ── §12.2.2/3 — acesso direto por id ─────────────────────────────────────── */

  it('recusa acesso por id a registro de outro Workspace', () => {
    const { store, bravo } = twoWorkspaces();

    // É este filtro — e não o das listagens — que fecha o WF-08: a API que executa
    // ferramenta resolve a sessão por id antes de qualquer outra coisa.
    expect(store.getProject(bravo.projectB.project_id)).toBeUndefined();
    expect(store.getSession(bravo.sessionB.session_id)).toBeNull();
    expect(store.getPersona(bravo.personaB.persona_id)).toBeUndefined();
  });

  it('devolve mensagens vazias para conversa de outro Workspace', () => {
    const { store, b, bravo } = twoWorkspaces();

    store.setActiveWorkspace(b.workspace_id);
    store.appendMessage({
      message_id: 'm1',
      session_id: bravo.sessionB.session_id,
      role: 'user',
      content: 'segredo de B',
      created_at: new Date().toISOString(),
    } as never);
    expect(store.getMessages(bravo.sessionB.session_id)).toHaveLength(1);

    store.setActiveWorkspace(WORKSPACE_DEFAULT_ID);
    expect(store.getMessages(bravo.sessionB.session_id)).toEqual([]);
  });

  /* ── auditoria ────────────────────────────────────────────────────────────── */

  it('filtra a leitura da auditoria, preservando os eventos de máquina', () => {
    const { store, b, bravo, a } = twoWorkspaces();

    const idsInA = store.listAuditEvents().map((e) => e.event_id);
    const scopedToB = store
      .listAuditEvents()
      .filter((e) => e.project_id === bravo.projectB.project_id);

    expect(scopedToB).toEqual([]);
    // O do próprio Workspace continua lá — filtro não é apagamento.
    expect(store.listAuditEvents().some((e) => e.project_id === a.projectA.project_id)).toBe(true);

    // Evento de máquina (sem projeto e sem sessão) aparece nos dois.
    store.pushAudit('settings.update', 'Timeout do Pi alterado', 'info');
    const machineInA = store.listAuditEvents().find((e) => e.kind === 'settings.update')!;
    store.setActiveWorkspace(b.workspace_id);
    expect(store.listAuditEvents().map((e) => e.event_id)).toContain(machineInA.event_id);
    expect(idsInA.length).toBeGreaterThan(0);
  });

  /* ── §12.2.7 — o estado do outro Workspace fica preservado ────────────────── */

  it('preserva o Workspace anterior ao trocar e voltar', () => {
    const { store, b, a } = twoWorkspaces();

    store.setActiveWorkspace(b.workspace_id);
    expect(store.listProjects().map((p) => p.project_id)).not.toContain(a.projectA.project_id);

    store.setActiveWorkspace(WORKSPACE_DEFAULT_ID);
    const back = store.listProjects();
    expect(back).toHaveLength(1);
    expect(back[0]!.project_id).toBe(a.projectA.project_id);
    expect(back[0]!.name).toBe('alfa');
  });

  it('carimba o Workspace ativo no que é criado depois da troca', () => {
    const { store, b } = twoWorkspaces();

    store.setActiveWorkspace(b.workspace_id);
    const criado = newProject(store, 'novo-em-b');

    expect(criado.workspace_id).toBe(b.workspace_id);
    store.setActiveWorkspace(WORKSPACE_DEFAULT_ID);
    expect(store.listProjects().map((p) => p.name)).not.toContain('novo-em-b');
  });

  it('faz a conversa herdar o Workspace do projeto, não o ativo', () => {
    // O §6.4 não aceita workspace do chamador: seria a porta lateral para escrever fora do
    // boundary. Aqui a herança é o que impede uma conversa órfã do próprio projeto.
    const { store, b } = twoWorkspaces();
    store.setActiveWorkspace(b.workspace_id);
    const projeto = newProject(store, 'herdeiro');

    expect(store.createSession({ project_id: projeto.project_id }).workspace_id).toBe(b.workspace_id);
  });

  /* ── §13.1.1 — identidade global, para o import não duplicar ──────────────── */

  it('encontra por identidade em qualquer Workspace, sem afrouxar o filtro', () => {
    const { store, bravo } = twoWorkspaces();

    // O filtro esconde…
    expect(store.getProject(bravo.projectB.project_id)).toBeUndefined();
    // …e o acessor de identidade acha, que é o que impede o import da F17 de concluir
    // "é novo" e adotar um project_id que já existe em outro ambiente.
    expect(store.findProjectAnyWorkspace(bravo.projectB.project_id)?.workspace_id).toBe(
      bravo.projectB.workspace_id,
    );
    expect(store.findSessionAnyWorkspace(bravo.sessionB.session_id)).toBeTruthy();
    expect(store.findPersonaAnyWorkspace(bravo.personaB.persona_id)).toBeTruthy();
    expect(store.findPromptTemplateAnyWorkspace(bravo.templateB.template_id)).toBeTruthy();
  });

  it('mantém ids únicos na instalação inteira, não por Workspace', () => {
    const { store, a, bravo } = twoWorkspaces();
    const ids = [a.projectA.project_id, bravo.projectB.project_id];

    expect(new Set(ids).size).toBe(2);
  });

  /* ── §6.2 — estado ativo e seus modos de falha ────────────────────────────── */

  it('persiste o Workspace ativo entre execuções', () => {
    const b = new JsonStore().createWorkspace({ name: 'Bravo' });
    new JsonStore().setActiveWorkspace(b.workspace_id);

    expect(new JsonStore().activeWorkspaceId()).toBe(b.workspace_id);
  });

  it('cai para o Default quando o ativo não existe mais', () => {
    // Caminho de um store restaurado de backup: o settings aponta para algo que sumiu.
    // Falhar aqui deixaria o app sem ambiente nenhum — a queda é silenciosa de propósito.
    const b = new JsonStore().createWorkspace({ name: 'Bravo' });
    new JsonStore().setActiveWorkspace(b.workspace_id);

    const raw = JSON.parse(fs.readFileSync(path.join(tmp, 'store.json'), 'utf8')) as Record<string, any>;
    raw.workspaces = raw.workspaces.filter((w: { workspace_id: string }) => w.workspace_id === WORKSPACE_DEFAULT_ID);
    fs.writeFileSync(path.join(tmp, 'store.json'), JSON.stringify(raw), 'utf8');

    expect(new JsonStore().activeWorkspaceId()).toBe(WORKSPACE_DEFAULT_ID);
  });

  it('cai para o Default quando o ativo foi arquivado', () => {
    const store = new JsonStore();
    const b = store.createWorkspace({ name: 'Bravo' });
    store.setActiveWorkspace(b.workspace_id);

    const raw = JSON.parse(fs.readFileSync(path.join(tmp, 'store.json'), 'utf8')) as Record<string, any>;
    raw.workspaces.find((w: { workspace_id: string }) => w.workspace_id === b.workspace_id).archived = true;
    fs.writeFileSync(path.join(tmp, 'store.json'), JSON.stringify(raw), 'utf8');

    expect(new JsonStore().activeWorkspaceId()).toBe(WORKSPACE_DEFAULT_ID);
  });

  it('recusa ativar Workspace inexistente ou arquivado', () => {
    const store = new JsonStore();
    const b = store.createWorkspace({ name: 'Bravo' });

    expect(() => store.setActiveWorkspace('nao-existe')).toThrow(/não encontrado/i);

    const raw = JSON.parse(fs.readFileSync(path.join(tmp, 'store.json'), 'utf8')) as Record<string, any>;
    raw.workspaces.find((w: { workspace_id: string }) => w.workspace_id === b.workspace_id).archived = true;
    fs.writeFileSync(path.join(tmp, 'store.json'), JSON.stringify(raw), 'utf8');

    expect(() => new JsonStore().setActiveWorkspace(b.workspace_id)).toThrow(/arquivado/i);
  });

  it('gera slug único quando dois Workspaces têm o mesmo nome', () => {
    const store = new JsonStore();
    const first = store.createWorkspace({ name: 'Cyber' });
    const second = store.createWorkspace({ name: 'Cyber' });

    expect(first.slug).toBe('cyber');
    expect(second.slug).toBe('cyber-2');
    expect(first.workspace_id).not.toBe(second.workspace_id);
  });
});
