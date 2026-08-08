/**
 * F19 Fase 1a — introdução de Workspaces (docs/feature-f19-workspaces.md §5).
 *
 * A migração precisa ser **semanticamente neutra**: quem atualiza reencontra no `Default`
 * exatamente o que tinha (critérios do §12.1). Estes testes escrevem um `store.json` no
 * formato da versão 1 e verificam o que o store devolve.
 *
 * O risco específico coberto aqui — e a razão de a Fase 0 ter existido — é o `workspace_id`
 * legado, que designava o sandbox do projeto: lido como ambiente, cada projeto antigo
 * acabaria num Workspace só seu. Ver também `sandbox-rename.test.ts`.
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { WORKSPACE_DEFAULT_ID, workspaceSlug } from '@pleiades/contracts';
import { JsonStore } from './json-store';

describe('F19 §5 — migração para Workspaces', () => {
  let tmp: string;
  const previous = process.env.PLEIADES_DATA_DIR;
  const storeFile = (): string => path.join(tmp, 'store.json');

  const writeV1 = (state: Record<string, unknown>): void => {
    fs.writeFileSync(storeFile(), JSON.stringify({ version: 1, messages: {}, audit: [], ...state }), 'utf8');
  };
  const readRaw = (): Record<string, any> => JSON.parse(fs.readFileSync(storeFile(), 'utf8'));

  beforeEach(() => {
    tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'pleiades-ws-'));
    process.env.PLEIADES_DATA_DIR = tmp;
  });

  afterEach(() => {
    if (previous === undefined) delete process.env.PLEIADES_DATA_DIR;
    else process.env.PLEIADES_DATA_DIR = previous;
    fs.rmSync(tmp, { recursive: true, force: true });
  });

  const project = (over: Record<string, unknown> = {}): Record<string, unknown> => ({
    project_id: 'proj_1',
    workspace_id: 'ws_legado_sandbox',
    name: 'Operação Alfa',
    root_path: '/tmp/alfa',
    default_provider: 'local',
    default_model: 'qwen2.5:14b',
    secrecy_profile: 'local_strict',
    default_inference_policy: 'local_only',
    default_workflow_ids: [],
    default_skill_ids: [],
    default_tool_ids: [],
    read_policy: 'workspace',
    write_policy: 'approval',
    command_policy: 'approval',
    network_policy: 'blocked',
    git_policy: 'manual',
    permission_profile: 'conservative',
    allowed_tools: [],
    archived: false,
    ...over,
  });

  const session = (over: Record<string, unknown> = {}): Record<string, unknown> => ({
    session_id: 'ses_1',
    title: 'Conversa',
    project_id: 'proj_1',
    persona_id: null,
    provider: 'local',
    model: 'qwen2.5:14b',
    inference_path: 'local_only',
    inference_policy: 'local_only',
    enabled_workflow_ids: [],
    enabled_skill_ids: [],
    enabled_tool_ids: [],
    created_at: '2026-01-01T00:00:00.000Z',
    updated_at: '2026-01-01T00:00:00.000Z',
    last_activity_at: '2026-01-01T00:00:00.000Z',
    storage_policy: 'clear',
    redaction_policy: 'off',
    continued_from_session_id: null,
    continued_to_session_id: null,
    ...over,
  });

  /* ── o Workspace reservado ────────────────────────────────────────────────── */

  it('cria exatamente um Default, builtin, em instalação nova', () => {
    const list = new JsonStore().listWorkspaces();

    expect(list).toHaveLength(1);
    expect(list[0]).toMatchObject({ workspace_id: WORKSPACE_DEFAULT_ID, name: 'Default', builtin: true, archived: false });
  });

  it('não duplica o Default a cada startup', () => {
    new JsonStore();
    new JsonStore();

    expect(new JsonStore().listWorkspaces()).toHaveLength(1);
  });

  it('reafirma as invariantes do Default num arquivo adulterado', () => {
    // Um store editado à mão (ou restaurado de backup antigo) não pode conseguir tornar o
    // Default excluível ou escondê-lo do seletor — `builtin` e `archived` são invariantes.
    new JsonStore();
    const raw = readRaw();
    raw.workspaces[0].builtin = false;
    raw.workspaces[0].archived = true;
    fs.writeFileSync(storeFile(), JSON.stringify(raw), 'utf8');

    const restored = new JsonStore().listWorkspaces()[0]!;
    expect(restored.builtin).toBe(true);
    expect(restored.archived).toBe(false);
  });

  /* ── neutralidade semântica ───────────────────────────────────────────────── */

  it('leva projetos e conversas anteriores para o Default, sem confundir com o sandbox', () => {
    writeV1({ projects: [project()], sessions: [session()] });

    const store = new JsonStore();
    const p = store.listProjects()[0]!;
    const s = store.listSessions()[0]!;

    expect(p.workspace_id).toBe(WORKSPACE_DEFAULT_ID);
    expect(s.workspace_id).toBe(WORKSPACE_DEFAULT_ID);
    // O valor legado foi para o sandbox, não para o ambiente.
    expect(p.sandbox_id).toBe('ws_legado_sandbox');
  });

  it('leva as conversas avulsas junto — elas eram globais por definição', () => {
    writeV1({ projects: [], sessions: [session({ session_id: 'ses_avulsa', project_id: null })] });

    expect(new JsonStore().listSessions()[0]!.workspace_id).toBe(WORKSPACE_DEFAULT_ID);
  });

  it('preserva ids, timestamps e conteúdo das conversas', () => {
    writeV1({
      projects: [project()],
      sessions: [session()],
      messages: { ses_1: [{ message_id: 'm1', session_id: 'ses_1', role: 'user', content: 'olá', created_at: '2026-01-01T00:00:00.000Z' }] },
    });

    const store = new JsonStore();
    const s = store.listSessions()[0]!;

    expect(s.session_id).toBe('ses_1');
    expect(s.created_at).toBe('2026-01-01T00:00:00.000Z');
    expect(store.getMessages('ses_1')).toHaveLength(1);
  });

  /* ── personas: as de sistema valem em todos ───────────────────────────────── */

  it('deixa persona de sistema sem Workspace e leva a do usuário para o Default', () => {
    writeV1({
      projects: [],
      sessions: [],
      personas: [
        { persona_id: 'psn_user', name: 'Minha', system_prompt: 'x', origin: 'local', created_at: '2026-01-01T00:00:00.000Z', updated_at: '2026-01-01T00:00:00.000Z' },
        { persona_id: 'psn_sys', name: 'Analista', system_prompt: 'y', origin: 'system', created_at: '2026-01-01T00:00:00.000Z', updated_at: '2026-01-01T00:00:00.000Z' },
      ],
    });

    const byId = new Map(new JsonStore().listPersonas().map((p) => [p.persona_id, p]));

    expect(byId.get('psn_user')!.workspace_id).toBe(WORKSPACE_DEFAULT_ID);
    // `null` = vale em todos: uma cópia por Workspace seria estado duplicado sem dono.
    expect(byId.get('psn_sys')!.workspace_id).toBeNull();
  });

  it('semeia as personas de sistema sem Workspace também em instalação nova', () => {
    const system = new JsonStore().listPersonas().filter((p) => p.origin === 'system');

    expect(system.length).toBeGreaterThan(0);
    for (const persona of system) expect(persona.workspace_id).toBeNull();
  });

  /* ── auditoria ────────────────────────────────────────────────────────────── */

  it('resolve o Workspace do evento pela sessão ou pelo projeto, e deixa o de máquina nulo', () => {
    writeV1({
      projects: [project()],
      sessions: [session()],
      audit: [
        { event_id: 'e_ses', kind: 'x', summary: 'via sessão', severity: 'info', timestamp: '2026-01-01T00:00:00.000Z', project_id: null, session_id: 'ses_1' },
        { event_id: 'e_proj', kind: 'x', summary: 'via projeto', severity: 'info', timestamp: '2026-01-01T00:00:00.000Z', project_id: 'proj_1', session_id: null },
        { event_id: 'e_maq', kind: 'settings.update', summary: 'de máquina', severity: 'info', timestamp: '2026-01-01T00:00:00.000Z', project_id: null, session_id: null },
      ],
    });

    const byId = new Map(new JsonStore().listAuditEvents().map((e) => [e.event_id, e]));

    expect(byId.get('e_ses')!.workspace_id).toBe(WORKSPACE_DEFAULT_ID);
    expect(byId.get('e_proj')!.workspace_id).toBe(WORKSPACE_DEFAULT_ID);
    expect(byId.get('e_maq')!.workspace_id).toBeNull();
  });

  /* ── carimbo nas escritas ─────────────────────────────────────────────────── */

  it('carimba o Workspace ativo ao criar projeto, conversa, persona e prompt', () => {
    const store = new JsonStore();

    const created = store.createProject({ name: 'Novo', root_path: '/tmp/novo', secrecy_profile: 'local_strict', permission_profile: 'conservative', git_policy: 'manual' });
    const conversa = store.createSession({ project_id: created.project_id });
    const avulsa = store.createSession({});
    const persona = store.savePersona({ name: 'P', system_prompt: 'x' });
    const template = store.savePromptTemplate({ title: 'T', body: 'b' });

    expect(created.workspace_id).toBe(WORKSPACE_DEFAULT_ID);
    expect(conversa.workspace_id).toBe(WORKSPACE_DEFAULT_ID);
    expect(avulsa.workspace_id).toBe(WORKSPACE_DEFAULT_ID);
    expect(persona.workspace_id).toBe(WORKSPACE_DEFAULT_ID);
    expect(template.workspace_id).toBe(WORKSPACE_DEFAULT_ID);
    // O sandbox continua sendo por projeto, e distinto do ambiente.
    expect(created.sandbox_id).not.toBe(created.workspace_id);
  });

  it('faz a conversa herdar o Workspace do projeto, não o ativo', () => {
    // Vale hoje trivialmente (só existe o Default) e é o que sustenta o §6.4 na Fase 1b:
    // a sessão nunca decide seu próprio ambiente.
    const store = new JsonStore();
    const created = store.createProject({ name: 'X', root_path: '/tmp/x', secrecy_profile: 'local_strict', permission_profile: 'conservative', git_policy: 'manual' });

    expect(store.createSession({ project_id: created.project_id }).workspace_id).toBe(created.workspace_id);
  });

  it('carimba o Workspace nos eventos de auditoria novos', () => {
    const store = new JsonStore();
    const created = store.createProject({ name: 'Y', root_path: '/tmp/y', secrecy_profile: 'local_strict', permission_profile: 'conservative', git_policy: 'manual' });

    const scoped = store.listAuditEvents().find((e) => e.project_id === created.project_id);
    expect(scoped?.workspace_id).toBe(WORKSPACE_DEFAULT_ID);
  });

  /* ── versão e idempotência ────────────────────────────────────────────────── */

  it('sobe a versão persistida para a corrente', () => {
    writeV1({ projects: [project()], sessions: [] });
    new JsonStore();

    // 1 → 2 (Workspaces) → 3 (overrides aninhados por Workspace, Fase 1c).
    expect(readRaw().version).toBe(3);
  });

  it('aninha por Workspace os overrides de skill/ferramenta que eram planos', () => {
    writeV1({
      projects: [],
      sessions: [],
      skillOverrides: { sk_exemplo: { enabled: false, origin: 'manual' } },
      toolOverrides: { tool_x: { enabled: true, origin: 'manual' } },
    });
    new JsonStore();

    const raw = readRaw();
    // Tudo o que existia pertencia ao ambiente único de antes.
    expect(raw.skillOverrides).toEqual({ default: { sk_exemplo: { enabled: false, origin: 'manual' } } });
    expect(raw.toolOverrides).toEqual({ default: { tool_x: { enabled: true, origin: 'manual' } } });
  });

  it('é idempotente — reabrir um store já migrado não muda nada', () => {
    writeV1({ projects: [project()], sessions: [session()] });
    new JsonStore();
    const first = readRaw();

    new JsonStore();
    const second = readRaw();

    expect(second.projects).toEqual(first.projects);
    expect(second.sessions).toEqual(first.sessions);
    expect(second.workspaces).toEqual(first.workspaces);
  });

  it('não regride um Workspace já atribuído', () => {
    // Antecipa a Fase 1b: quando existirem outros Workspaces, reabrir o app não pode puxar
    // registros de volta para o Default.
    writeV1({ projects: [project({ workspace_id: 'cyber' })], sessions: [session({ workspace_id: 'cyber' })] });
    // Note: aqui `workspace_id` já está no sentido novo, porque o rename da Fase 0 só age
    // quando `sandbox_id` está ausente — por isso o fixture o fornece.
    const raw = readRaw();
    raw.projects[0].sandbox_id = 'sb_1';
    raw.sessions[0].sandbox_id = 'sb_1';
    raw.version = 2;
    fs.writeFileSync(storeFile(), JSON.stringify(raw), 'utf8');

    // Consultado pelo acessor NÃO-filtrado de propósito: o alvo aqui é a migração, não o
    // isolamento — com o Default ativo, `listProjects` esconde `cyber`, e esconder é o
    // comportamento certo (§6.3). O isolamento tem seus próprios testes.
    const store = new JsonStore();
    expect(store.findProjectAnyWorkspace('proj_1')!.workspace_id).toBe('cyber');
    expect(store.findSessionAnyWorkspace('ses_1')!.workspace_id).toBe('cyber');
  });

  /* ── slug ─────────────────────────────────────────────────────────────────── */

  it('gera slug legível a partir do nome', () => {
    expect(workspaceSlug('Perícia de Local e Plantão')).toBe('pericia-de-local-e-plantao');
    expect(workspaceSlug('Cyber')).toBe('cyber');
    expect(workspaceSlug('!!!')).toBe('workspace');
  });
});
