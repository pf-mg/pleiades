/**
 * Migração `workspace_id` → `sandbox_id` (docs/workspaces-and-packs.md §1.1).
 *
 * O campo antigo era o sandbox de arquivos do projeto, 1:1 com ele. O nome foi liberado
 * para o Workspace, que agrupa projetos — outro conceito e outra cardinalidade. Sem esta
 * normalização, um store gravado antes desta versão chegaria à próxima migração com um
 * `workspace_id` que ela leria como se fosse dela, associando o projeto ao Workspace errado.
 *
 * O teste escreve um `store.json` no formato ANTIGO e verifica o que o store devolve.
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { WORKSPACE_DEFAULT_ID } from '@pleiades/contracts';
import { JsonStore } from './json-store';

describe('§1.1 — rename workspace_id → sandbox_id', () => {
  let tmp: string;
  const previous = process.env.PLEIADES_DATA_DIR;

  const writeLegacyStore = (state: unknown): void => {
    fs.writeFileSync(path.join(tmp, 'store.json'), JSON.stringify(state), 'utf8');
  };

  beforeEach(() => {
    tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'pleiades-sandbox-'));
    process.env.PLEIADES_DATA_DIR = tmp;
  });

  afterEach(() => {
    if (previous === undefined) delete process.env.PLEIADES_DATA_DIR;
    else process.env.PLEIADES_DATA_DIR = previous;
    fs.rmSync(tmp, { recursive: true, force: true });
  });

  const legacyProject = {
    project_id: 'proj_antigo',
    workspace_id: 'ws_valor_preservado',
    name: 'Caso anterior à migração',
    root_path: '/tmp/caso',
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
  };

  const legacySession = {
    session_id: 'ses_antiga',
    title: 'Conversa anterior à migração',
    project_id: 'proj_antigo',
    workspace_id: 'ws_valor_preservado',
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
  };

  it('preserva o valor do id e abandona a chave antiga', () => {
    writeLegacyStore({ version: 1, projects: [legacyProject], sessions: [legacySession], messages: {}, audit: [] });

    const store = new JsonStore();
    const project = store.listProjects()[0]!;
    const session = store.listSessions()[0]!;

    // O valor é opaco e nada o exibe: renomear a chave basta, e mexer no valor quebraria
    // qualquer referência futura a ele.
    expect(project.sandbox_id).toBe('ws_valor_preservado');
    expect(session.sandbox_id).toBe('ws_valor_preservado');

    // `workspace_id` volta a existir na F19, com OUTRO significado: o ambiente. O que este
    // teste protege é justamente que o valor legado NÃO vazou para ele — se tivesse vazado,
    // cada projeto antigo teria acabado num Workspace só seu, em vez de no Default.
    expect(project.workspace_id).toBe(WORKSPACE_DEFAULT_ID);
    expect(session.workspace_id).toBe(WORKSPACE_DEFAULT_ID);
    expect(project.workspace_id).not.toBe(project.sandbox_id);
  });

  it("converte read_policy 'workspace' em 'project'", () => {
    writeLegacyStore({ version: 1, projects: [legacyProject], sessions: [], messages: {}, audit: [] });

    expect(new JsonStore().listProjects()[0]!.read_policy).toBe('project');
  });

  it('não toca em registros já migrados', () => {
    const migrated = { ...legacyProject, sandbox_id: 'sb_novo', read_policy: 'project' } as Record<string, unknown>;
    delete migrated.workspace_id;
    writeLegacyStore({ version: 1, projects: [migrated], sessions: [], messages: {}, audit: [] });

    const project = new JsonStore().listProjects()[0]!;
    expect(project.sandbox_id).toBe('sb_novo');
    expect(project.read_policy).toBe('project');
  });

  it('não deixa a chave antiga sobrescrever a nova quando as duas existem', () => {
    // Cenário de downgrade/upgrade: uma versão nova gravou `sandbox_id`, uma versão antiga
    // reintroduziu `workspace_id`. O nome novo é a fonte da verdade.
    const both = { ...legacyProject, sandbox_id: 'sb_correto' };
    writeLegacyStore({ version: 1, projects: [both], sessions: [], messages: {}, audit: [] });

    const project = new JsonStore().listProjects()[0]!;
    expect(project.sandbox_id).toBe('sb_correto');
    // O `workspace_id` legado do fixture era um sandbox: não pode ter sido adotado como
    // ambiente nem ter sobrescrito o `sandbox_id` já correto.
    expect(project.workspace_id).toBe(WORKSPACE_DEFAULT_ID);
  });

  it('grava o formato novo de volta em disco', () => {
    writeLegacyStore({ version: 1, projects: [legacyProject], sessions: [legacySession], messages: {}, audit: [] });

    // A construção do store já persiste (semeadura de personas de sistema).
    new JsonStore();

    const raw = fs.readFileSync(path.join(tmp, 'store.json'), 'utf8');
    const persisted = JSON.parse(raw) as { version: number; projects: { workspace_id: string; sandbox_id: string }[] };
    expect(persisted.version).toBe(2);
    expect(persisted.projects[0]!.sandbox_id).toBe('ws_valor_preservado');
    expect(persisted.projects[0]!.workspace_id).toBe(WORKSPACE_DEFAULT_ID);
  });
});
