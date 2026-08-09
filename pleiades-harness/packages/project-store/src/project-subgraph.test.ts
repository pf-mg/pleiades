/**
 * F17 Fase 0 — o subgrafo do projeto, a cascata de exclusão, o escopo da auditoria e a
 * atomicidade da escrita.
 *
 * Exercita o `JsonStore` de verdade contra um `~/.pleiades` temporário (via
 * `PLEIADES_DATA_DIR`), não um dublê: o que se quer garantir aqui é justamente que nenhuma
 * coleção com `project_id` fique de fora, e um dublê repetiria o esquecimento que o teste
 * existe para pegar.
 */
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { JsonStore, dataDir } from './json-store';
import { projectSubgraph } from './project-subgraph';
import type { BatchRun, BatchRunItem, DataSource, KnowledgeBundle } from '@pleiades/contracts';

const dirs: string[] = [];
const ORIGINAL_DATA_DIR = process.env.PLEIADES_DATA_DIR;

function freshStore(): JsonStore {
  const dir = mkdtempSync(join(tmpdir(), 'pleiades-subgraph-'));
  dirs.push(dir);
  process.env.PLEIADES_DATA_DIR = dir;
  return new JsonStore();
}

beforeEach(() => {
  // `process.env.X = undefined` grava a string "undefined" — apagar é o que zera de fato.
  delete process.env.PLEIADES_DATA_DIR;
});

afterEach(() => {
  for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true });
  if (ORIGINAL_DATA_DIR === undefined) delete process.env.PLEIADES_DATA_DIR;
  else process.env.PLEIADES_DATA_DIR = ORIGINAL_DATA_DIR;
});

function seedProject(store: JsonStore, name: string) {
  const project = store.createProject({
    name,
    root_path: `/tmp/${name}`,
    secrecy_profile: 'local_strict',
    permission_profile: 'conservative',
    git_policy: 'manual',
  });

  const session = store.createSession({ project_id: project.project_id, title: `Conversa de ${name}` });
  store.appendMessage({
    message_id: `msg_${name}`,
    session_id: session.session_id,
    role: 'user',
    content: 'olá',
    mentions: [],
    images: [
      {
        image_id: `img_${name}`,
        relative_path: `.pleiades/pasted-images/img_${name}.png`,
        mime_type: 'image/png',
        width: null,
        height: null,
        size_bytes: 10,
        source: 'clipboard',
        created_at: new Date().toISOString(),
      },
    ],
    streaming: false,
    created_at: new Date().toISOString(),
    tool_call_ids: [],
    diff_proposal_id: null,
  });

  const source: DataSource = {
    source_id: `src_${name}`,
    project_id: project.project_id,
    relative_path: 'dados.csv',
    format: 'csv',
    view_name: `v_${name}`,
    registered_at: new Date().toISOString(),
    last_refreshed_at: null,
    row_count: null,
  };
  store.addDataSource(source);

  const bundle: KnowledgeBundle = {
    bundle_id: `kb_${name}`,
    project_id: project.project_id,
    workspace_id: null,
    name: `Wiki ${name}`,
    root_path: `/tmp/${name}/wiki`,
    root_relative_path: 'wiki',
    entry_file: 'index.md',
    default_active: true,
    doc_count: 3,
    validation: { status: 'unvalidated', issues: [], validated_at: null },
    registered_at: new Date().toISOString(),
  };
  store.addKnowledgeBundle(bundle);

  const routine = store.saveRoutine(
    {
      name: `Rotina ${name}`,
      project_id: project.project_id,
      action: { kind: 'persona_task', persona_id: `per_${name}`, task_prompt: 'faça algo' },
    },
    'local_only',
  );

  const run: BatchRun = {
    run_id: `run_${name}`,
    routine_id: routine.routine_id,
    project_id: project.project_id,
    input: { kind: 'files', relative_paths: ['a.pdf'] },
    schedule: { kind: 'now' },
    items_total: 1,
    max_concurrency: 1,
    status: 'succeeded',
    created_at: new Date().toISOString(),
    started_at: null,
    finished_at: null,
    summary: '',
    summary_session_id: null,
  };
  const items: BatchRunItem[] = [
    {
      item_id: `it_${name}`,
      run_id: run.run_id,
      input_ref: 'a.pdf',
      session_id: null,
      status: 'succeeded',
      error: null,
      summary: '',
      output_path: null,
    },
  ];
  store.createBatchRun(run, items);

  return { project, session, routine, run };
}

describe('projectSubgraph', () => {
  it('reúne o subgrafo inteiro e deixa fora os caminhos da máquina', () => {
    const store = freshStore();
    const { project, session } = seedProject(store, 'alfa');

    const sub = projectSubgraph(store, project.project_id);

    expect(sub.project.project_id).toBe(project.project_id);
    expect(sub.project).not.toHaveProperty('root_path');
    expect(sub.root_path).toBe('/tmp/alfa');

    expect(sub.sessions).toHaveLength(1);
    expect(sub.sessions[0]!.session.session_id).toBe(session.session_id);
    expect(sub.sessions[0]!.messages).toHaveLength(1);

    expect(sub.dataSources).toHaveLength(1);
    expect(sub.routines).toHaveLength(1);
    expect(sub.batchRuns).toHaveLength(1);
    expect(sub.batchRuns[0]!.items).toHaveLength(1);

    expect(sub.knowledgeBundles).toHaveLength(1);
    expect(sub.knowledgeBundles[0]).not.toHaveProperty('root_path');
    expect(sub.knowledgeBundles[0]!.root_relative_path).toBe('wiki');

    expect(sub.pastedImagePaths).toEqual(['.pleiades/pasted-images/img_alfa.png']);
  });

  it('não vaza nada de um projeto vizinho', () => {
    const store = freshStore();
    const { project } = seedProject(store, 'alfa');
    seedProject(store, 'beta');

    const sub = projectSubgraph(store, project.project_id);

    expect(sub.sessions).toHaveLength(1);
    expect(sub.dataSources.every((d) => d.project_id === project.project_id)).toBe(true);
    expect(sub.routines.every((r) => r.project_id === project.project_id)).toBe(true);
    expect(sub.batchRuns.every((r) => r.run.project_id === project.project_id)).toBe(true);
    expect(sub.knowledgeBundles).toHaveLength(1);
    // Todo evento do subgrafo é deste projeto: ou traz o id, ou veio de uma sessão dele.
    const sessionIds = new Set(sub.sessions.map((s) => s.session.session_id));
    expect(
      sub.audit.every(
        (e) => e.project_id === project.project_id || (e.session_id !== null && sessionIds.has(e.session_id)),
      ),
    ).toBe(true);
    expect(sub.audit.some((e) => e.summary.includes('beta'))).toBe(false);
  });

  it('colhe as referências a recursos globais das sessões e das rotinas', () => {
    const store = freshStore();
    const { project, session } = seedProject(store, 'alfa');
    store.updateSession(session.session_id, {
      enabled_skill_ids: ['sk_ocr'],
      enabled_tool_ids: ['tl_pdf', 'tl_pdf'],
    });

    const sub = projectSubgraph(store, project.project_id);

    expect(sub.references.persona_ids).toContain('per_alfa'); // vem da ação da rotina
    expect(sub.references.skill_package_ids).toContain('sk_ocr');
    expect(sub.references.tool_package_ids).toEqual(['tl_pdf']); // sem duplicata
  });

  it('recusa projeto inexistente', () => {
    const store = freshStore();
    expect(() => projectSubgraph(store, 'proj_fantasma')).toThrow(/não encontrado/);
  });
});

describe('deleteProject', () => {
  it('não deixa órfão em nenhuma coleção com project_id', () => {
    const store = freshStore();
    const { project, routine, run } = seedProject(store, 'alfa');
    seedProject(store, 'beta');

    store.deleteProject(project.project_id);

    expect(store.listProjects().some((p) => p.project_id === project.project_id)).toBe(false);
    expect(store.listSessions().some((s) => s.project_id === project.project_id)).toBe(false);
    expect(store.listDataSources(project.project_id)).toHaveLength(0);
    expect(store.listKnowledgeBundles(project.project_id)).toHaveLength(0);
    expect(store.listRoutines().some((r) => r.routine_id === routine.routine_id)).toBe(false);
    expect(store.listBatchRuns().some((r) => r.run_id === run.run_id)).toBe(false);
    expect(store.listBatchRunItems(run.run_id)).toHaveLength(0);

    // O vizinho fica intacto — a cascata não pode ser ampla demais.
    expect(store.listProjects()).toHaveLength(1);
    expect(store.listRoutines()).toHaveLength(1);
    expect(store.listBatchRuns()).toHaveLength(1);
  });

  it('preserva a auditoria, inclusive o evento da própria exclusão', () => {
    const store = freshStore();
    const { project } = seedProject(store, 'alfa');
    const before = store.listAuditEvents().length;

    store.deleteProject(project.project_id);

    const after = store.listAuditEvents();
    expect(after.length).toBe(before + 1);
    expect(after.some((e) => e.kind === 'project.delete' && e.project_id === project.project_id)).toBe(true);
  });
});

describe('escopo da auditoria', () => {
  it('filtra por projeto, incluindo eventos que só têm session_id', () => {
    const store = freshStore();
    const { project, session } = seedProject(store, 'alfa');
    seedProject(store, 'beta');

    store.pushAudit('tool.exec', 'ferramenta rodou na conversa', 'info', { session_id: session.session_id });
    store.pushAudit('model.inventory', 'inventário atualizado', 'info'); // máquina

    const doProjeto = store.listAuditEvents({ project_id: project.project_id });
    expect(doProjeto.some((e) => e.kind === 'tool.exec')).toBe(true);
    expect(doProjeto.some((e) => e.kind === 'model.inventory')).toBe(false);
    expect(store.listAuditEvents().some((e) => e.kind === 'model.inventory')).toBe(true);
  });

  it('herda o projeto da sessão quando só o session_id é informado', () => {
    const store = freshStore();
    const { project, session } = seedProject(store, 'alfa');

    store.pushAudit('tool.exec', 'x', 'info', { session_id: session.session_id });

    const evento = store.listAuditEvents().find((e) => e.kind === 'tool.exec')!;
    expect(evento.project_id).toBe(project.project_id);
    expect(evento.session_id).toBe(session.session_id);
  });

  it('evento de máquina nasce sem escopo', () => {
    const store = freshStore();
    store.pushAudit('model.inventory', 'x', 'info');
    const evento = store.listAuditEvents().find((e) => e.kind === 'model.inventory')!;
    expect(evento.project_id).toBeNull();
    expect(evento.session_id).toBeNull();
  });
});

describe('persist atômico', () => {
  it('não deixa temporário para trás e mantém o store legível', () => {
    const store = freshStore();
    seedProject(store, 'alfa');

    const dir = dataDir();
    const sobras = readdirSync(dir).filter((f) => f.includes('.tmp-'));
    expect(sobras).toEqual([]);

    const file = join(dir, 'store.json');
    expect(existsSync(file)).toBe(true);
    expect(() => JSON.parse(readFileSync(file, 'utf8'))).not.toThrow();
  });
});
