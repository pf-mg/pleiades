/**
 * F17 Fase 1 — round-trip real do pacote de projeto (§12, critérios de aceite).
 *
 * Duas "máquinas", cada uma com seu `~/.pleiades` (via `PLEIADES_DATA_DIR`) e sua pasta de
 * projeto. Exercita a pilha de verdade — `JsonStore` → `projectSubgraph` → pacote em disco →
 * `JsonStore` limpo → adoção —, porque o que se quer provar é justamente que nada do caso
 * fica pelo caminho.
 */
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { JsonStore } from './json-store';
import { projectSubgraph } from './project-subgraph';
import {
  PROJECT_BUNDLE_MANIFEST_FILE,
  computeSessionConflicts,
  importProjectBundle,
  importWarnings,
  openProjectBundle,
  readProjectBundle,
  restorePastedImages,
  restoreWorkspaceFiles,
  writeProjectBundle,
} from './project-bundle';
import { projectPolicyDifferences } from '@pleiades/contracts';
import type { BatchRun, BatchRunItem, DataSource, KnowledgeBundle, Project, Session } from '@pleiades/contracts';

const NOW = '2026-08-05T12:00:00.000Z';
const NODE_TOKEN = 'nd_segredo_que_nunca_pode_viajar';

const temps: string[] = [];
const ORIGINAL_DATA_DIR = process.env.PLEIADES_DATA_DIR;

function tempDir(prefix: string): string {
  const dir = mkdtempSync(join(tmpdir(), prefix));
  temps.push(dir);
  return dir;
}

/** Uma máquina = um data dir próprio. O store resolve `dataDir()` no construtor. */
function machine(): JsonStore {
  process.env.PLEIADES_DATA_DIR = tempDir('pleiades-machine-');
  const store = new JsonStore();
  delete process.env.PLEIADES_DATA_DIR;
  return store;
}

beforeEach(() => {
  delete process.env.PLEIADES_DATA_DIR;
});

afterEach(() => {
  for (const d of temps.splice(0)) rmSync(d, { recursive: true, force: true });
  if (ORIGINAL_DATA_DIR === undefined) delete process.env.PLEIADES_DATA_DIR;
  else process.env.PLEIADES_DATA_DIR = ORIGINAL_DATA_DIR;
});

interface Seeded {
  store: JsonStore;
  project: Project;
  session: Session;
  root: string;
}

/** Um caso completo: conversa com imagem colada, fonte de dados, wiki, rotina e um run. */
function seedCase(name = 'Caso Alfa'): Seeded {
  const store = machine();
  const root = tempDir('pleiades-projeto-');

  const project = store.createProject({
    name,
    root_path: root,
    secrecy_profile: 'local_strict',
    permission_profile: 'conservative',
    git_policy: 'manual',
  });

  // Arquivos reais na pasta do caso.
  writeFileSync(join(root, 'dados.csv'), 'a,b\n1,2\n', 'utf8');
  mkdirSync(join(root, 'wiki'), { recursive: true });
  writeFileSync(join(root, 'wiki', 'index.md'), '# Sumário\n', 'utf8');
  mkdirSync(join(root, 'node_modules', 'lixo'), { recursive: true });
  writeFileSync(join(root, 'node_modules', 'lixo', 'grande.bin'), 'x'.repeat(1000), 'utf8');
  mkdirSync(join(root, '.pleiades', 'pasted-images'), { recursive: true });
  writeFileSync(join(root, '.pleiades', 'pasted-images', 'img_1.png'), 'PNG-FAKE', 'utf8');

  const session = store.createSession({ project_id: project.project_id, title: 'Análise inicial' });
  store.updateSession(session.session_id, { enabled_tool_ids: ['tl_pdf'] });
  store.appendMessage({
    message_id: 'msg_1',
    session_id: session.session_id,
    role: 'user',
    content: 'veja esta imagem',
    mentions: [],
    images: [
      {
        image_id: 'img_1',
        relative_path: '.pleiades/pasted-images/img_1.png',
        mime_type: 'image/png',
        width: null,
        height: null,
        size_bytes: 8,
        source: 'clipboard',
        created_at: NOW,
      },
    ],
    streaming: false,
    created_at: NOW,
    tool_call_ids: [],
    diff_proposal_id: null,
  });
  store.appendMessage({
    message_id: 'msg_2',
    session_id: session.session_id,
    role: 'assistant',
    content: 'resposta do modelo',
    mentions: [],
    streaming: false,
    created_at: NOW,
    tool_call_ids: [],
    diff_proposal_id: null,
  });

  const source: DataSource = {
    source_id: 'src_1',
    project_id: project.project_id,
    relative_path: 'dados.csv',
    format: 'csv',
    view_name: 'v_dados',
    registered_at: NOW,
    last_refreshed_at: null,
    row_count: 1,
  };
  store.addDataSource(source);

  const bundle: KnowledgeBundle = {
    bundle_id: 'kb_1',
    project_id: project.project_id,
    workspace_id: null,
    name: 'Wiki do caso',
    root_path: join(root, 'wiki'),
    root_relative_path: 'wiki',
    entry_file: 'index.md',
    default_active: true,
    doc_count: 1,
    validation: { status: 'unvalidated', issues: [], validated_at: null },
    registered_at: NOW,
  };
  store.addKnowledgeBundle(bundle);

  const routine = store.saveRoutine(
    {
      name: 'Classificar ofícios',
      project_id: project.project_id,
      action: { kind: 'persona_task', persona_id: 'per_perito', task_prompt: 'classifique $item.file' },
    },
    'local_only',
  );
  const run: BatchRun = {
    run_id: 'run_1',
    routine_id: routine.routine_id,
    project_id: project.project_id,
    input: { kind: 'files', relative_paths: ['dados.csv'] },
    schedule: { kind: 'now' },
    items_total: 1,
    max_concurrency: 1,
    status: 'succeeded',
    created_at: NOW,
    started_at: NOW,
    finished_at: NOW,
    summary: '1 ok',
    summary_session_id: null,
  };
  const items: BatchRunItem[] = [
    {
      item_id: 'it_1',
      run_id: 'run_1',
      input_ref: 'dados.csv',
      session_id: null,
      status: 'succeeded',
      error: null,
      summary: 'ok',
      output_path: null,
    },
  ];
  store.createBatchRun(run, items);

  // Um segredo plausível no ambiente, para o teste de vazamento.
  store.pushAudit('node.register', 'Nodo registrado', 'notice');

  return { store, project, session, root };
}

function exportTo(seed: Seeded, dest: string, mode: 'metadata' | 'full' = 'metadata'): void {
  writeProjectBundle(
    {
      subgraph: projectSubgraph(seed.store, seed.project.project_id),
      mode,
      instructions: '# Instruções do caso\nSempre citar a fonte.\n',
      resources: null,
      now: NOW,
      label: 'perito',
    },
    dest,
  );
}

describe('round-trip do pacote de projeto', () => {
  it('leva o caso inteiro para uma máquina limpa (modo metadata, pasta)', () => {
    const seed = seedCase();
    const dest = join(tempDir('pleiades-out-'), 'caso');
    exportTo(seed, dest);

    const destino = machine();
    const destRoot = tempDir('pleiades-destino-');
    const opened = openProjectBundle(dest);
    const data = readProjectBundle(opened.root);

    const escritas: [string, string][] = [];
    const out = importProjectBundle(destino, data, {
      rootPath: destRoot,
      writeInstructions: (r, t) => escritas.push([r, t]),
    });
    restorePastedImages(opened.root, data, destRoot);
    opened.cleanup();

    // Identidade preservada — é o que faz reimportar atualizar em vez de duplicar.
    expect(out.project.project_id).toBe(seed.project.project_id);
    expect(out.project.name).toBe('Caso Alfa');
    expect(out.project.root_path).toBe(destRoot);
    expect(out.project.secrecy_profile).toBe('local_strict');

    const sessions = destino.listSessions();
    expect(sessions).toHaveLength(1);
    expect(sessions[0]!.session_id).toBe(seed.session.session_id);
    expect(sessions[0]!.enabled_tool_ids).toEqual(['tl_pdf']);

    const messages = destino.getMessages(seed.session.session_id);
    expect(messages.map((m) => m.message_id)).toEqual(['msg_1', 'msg_2']);
    expect(messages[0]!.images?.[0]!.relative_path).toBe('.pleiades/pasted-images/img_1.png');

    expect(destino.listDataSources(out.project.project_id)).toHaveLength(1);
    expect(destino.listRoutines()).toHaveLength(1);
    expect(destino.listBatchRuns()).toHaveLength(1);
    expect(destino.listBatchRunItems('run_1')).toHaveLength(1);

    // Instruções chegam pelo callback (escrever na pasta é do chamador).
    expect(escritas).toEqual([[destRoot, '# Instruções do caso\nSempre citar a fonte.\n']]);

    // A imagem colada foi devolvida ao caminho que a mensagem declara.
    expect(readFileSync(join(destRoot, '.pleiades', 'pasted-images', 'img_1.png'), 'utf8')).toBe('PNG-FAKE');

    // A fonte de dados aponta para arquivo que não veio: modo "só o caso".
    expect(out.missingDataFiles).toEqual(['dados.csv']);
  });

  it('funciona igual em .zip', () => {
    const seed = seedCase();
    const dest = join(tempDir('pleiades-out-'), 'caso.zip');
    exportTo(seed, dest);
    expect(existsSync(dest)).toBe(true);

    const destino = machine();
    const opened = openProjectBundle(dest);
    expect(opened.fromZip).toBe(true);
    const data = readProjectBundle(opened.root);
    const out = importProjectBundle(destino, data, { rootPath: tempDir('pleiades-destino-') });
    opened.cleanup();

    expect(out.project.project_id).toBe(seed.project.project_id);
    expect(destino.getMessages(seed.session.session_id)).toHaveLength(2);
  });

  it('rederiva o caminho da wiki a partir da pasta escolhida no destino', () => {
    const seed = seedCase();
    const dest = join(tempDir('pleiades-out-'), 'caso');
    exportTo(seed, dest);

    // O pacote não pode conter nenhum caminho absoluto da máquina de origem.
    const bruto = readFileSync(join(dest, 'knowledge.json'), 'utf8');
    expect(bruto).not.toContain(seed.root);
    expect(readFileSync(join(dest, 'project.json'), 'utf8')).not.toContain(seed.root);

    const destino = machine();
    const destRoot = tempDir('pleiades-destino-');
    const data = readProjectBundle(dest);
    const out = importProjectBundle(destino, data, { rootPath: destRoot });

    const bundles = destino.listKnowledgeBundles(out.project.project_id);
    expect(bundles).toHaveLength(1);
    expect(bundles[0]!.root_path).toBe(join(destRoot, 'wiki'));
    expect(bundles[0]!.root_relative_path).toBe('wiki');
  });

  it('leva a trilha de auditoria do caso, e só a dele', () => {
    const seed = seedCase();
    const dest = join(tempDir('pleiades-out-'), 'caso');
    exportTo(seed, dest);

    const linhas = readFileSync(join(dest, 'audit.jsonl'), 'utf8').trim().split('\n');
    const eventos = linhas.map((l) => JSON.parse(l) as { kind: string; project_id: string | null });
    expect(eventos.length).toBeGreaterThan(0);
    expect(eventos.some((e) => e.kind === 'project.create')).toBe(true);
    // `node.register` é evento de máquina — não pertence ao caso.
    expect(eventos.some((e) => e.kind === 'node.register')).toBe(false);

    const destino = machine();
    const data = readProjectBundle(dest);
    importProjectBundle(destino, data, { rootPath: tempDir('pleiades-destino-') });
    expect(destino.listAuditEvents({ project_id: seed.project.project_id }).length).toBeGreaterThan(0);
  });

  it('não deixa segredo nenhum no pacote', () => {
    process.env.PLEIADES_NODE_TOKEN = NODE_TOKEN;
    try {
      const seed = seedCase();
      const dest = join(tempDir('pleiades-out-'), 'caso.zip');
      exportTo(seed, dest, 'full');
      const bytes = readFileSync(dest);
      expect(bytes.includes(Buffer.from(NODE_TOKEN, 'utf8'))).toBe(false);
    } finally {
      delete process.env.PLEIADES_NODE_TOKEN;
    }
  });
});

describe('modo full', () => {
  it('leva os arquivos do workspace e exclui o que é derivável', () => {
    const seed = seedCase();
    const dest = join(tempDir('pleiades-out-'), 'caso');
    exportTo(seed, dest, 'full');

    expect(existsSync(join(dest, 'workspace', 'dados.csv'))).toBe(true);
    expect(existsSync(join(dest, 'workspace', 'wiki', 'index.md'))).toBe(true);
    // node_modules e .pleiades ficam de fora (este último já viaja como pasted-images/).
    expect(existsSync(join(dest, 'workspace', 'node_modules'))).toBe(false);
    expect(existsSync(join(dest, 'workspace', '.pleiades'))).toBe(false);

    const destRoot = tempDir('pleiades-destino-');
    const { written, skipped } = restoreWorkspaceFiles(dest, destRoot);
    expect(written).toBe(2);
    expect(skipped).toEqual([]);
    expect(readFileSync(join(destRoot, 'dados.csv'), 'utf8')).toBe('a,b\n1,2\n');
  });

  it('nunca sobrescreve arquivo que já existe no destino', () => {
    const seed = seedCase();
    const dest = join(tempDir('pleiades-out-'), 'caso');
    exportTo(seed, dest, 'full');

    const destRoot = tempDir('pleiades-destino-');
    writeFileSync(join(destRoot, 'dados.csv'), 'NAO SOBRESCREVER', 'utf8');
    const { written, skipped } = restoreWorkspaceFiles(dest, destRoot);

    expect(skipped).toContain('dados.csv');
    expect(written).toBe(1);
    expect(readFileSync(join(destRoot, 'dados.csv'), 'utf8')).toBe('NAO SOBRESCREVER');
  });

  it('no modo full a fonte de dados resolve para arquivo existente', () => {
    const seed = seedCase();
    const dest = join(tempDir('pleiades-out-'), 'caso');
    exportTo(seed, dest, 'full');

    const destino = machine();
    const destRoot = tempDir('pleiades-destino-');
    const data = readProjectBundle(dest);
    restoreWorkspaceFiles(dest, destRoot);
    const out = importProjectBundle(destino, data, { rootPath: destRoot });

    expect(out.missingDataFiles).toEqual([]);
  });
});

describe('reimportação', () => {
  it('atualiza em vez de duplicar', () => {
    const seed = seedCase();
    const dest = join(tempDir('pleiades-out-'), 'caso');
    exportTo(seed, dest);

    const destino = machine();
    const destRoot = tempDir('pleiades-destino-');
    const data = readProjectBundle(dest);
    importProjectBundle(destino, data, { rootPath: destRoot });
    importProjectBundle(destino, readProjectBundle(dest), { rootPath: destRoot });

    expect(destino.listProjects()).toHaveLength(1);
    expect(destino.listSessions()).toHaveLength(1);
    expect(destino.getMessages(seed.session.session_id)).toHaveLength(2);
    expect(destino.listDataSources(seed.project.project_id)).toHaveLength(1);
    expect(destino.listKnowledgeBundles(seed.project.project_id)).toHaveLength(1);
    expect(destino.listRoutines()).toHaveLength(1);
  });

  it('a auditoria é união por event_id, nunca substituição', () => {
    const seed = seedCase();
    const dest = join(tempDir('pleiades-out-'), 'caso');
    exportTo(seed, dest);

    const destino = machine();
    const data = readProjectBundle(dest);
    importProjectBundle(destino, data, { rootPath: tempDir('pleiades-destino-') });
    const depoisDoPrimeiro = destino.listAuditEvents().length;
    importProjectBundle(destino, readProjectBundle(dest), { rootPath: tempDir('pleiades-destino-') });

    expect(destino.listAuditEvents().length).toBe(depoisDoPrimeiro);
  });

  it('classifica o conflito de sessão pelo conteúdo e pela data', () => {
    const seed = seedCase();
    const dest = join(tempDir('pleiades-out-'), 'caso');
    exportTo(seed, dest);

    const destino = machine();
    const data = readProjectBundle(dest);
    importProjectBundle(destino, data, { rootPath: tempDir('pleiades-destino-') });

    // Idêntico logo após importar.
    expect(computeSessionConflicts(destino, data.sessions)[0]!.local_match).toBe('identical');

    // Continuou a conversa localmente → o local é mais recente, e o default protege.
    destino.appendMessage({
      message_id: 'msg_3',
      session_id: seed.session.session_id,
      role: 'user',
      content: 'mais uma pergunta',
      mentions: [],
      streaming: false,
      created_at: new Date().toISOString(),
      tool_call_ids: [],
      diff_proposal_id: null,
    });
    destino.updateSession(seed.session.session_id, { updated_at: new Date().toISOString() });
    expect(computeSessionConflicts(destino, data.sessions)[0]!.local_match).toBe('local_newer');
  });

  it('duplicar cria uma segunda conversa e não toca na local', () => {
    const seed = seedCase();
    const dest = join(tempDir('pleiades-out-'), 'caso');
    exportTo(seed, dest);

    const destino = machine();
    const destRoot = tempDir('pleiades-destino-');
    const data = readProjectBundle(dest);
    importProjectBundle(destino, data, { rootPath: destRoot });

    // Diverge localmente e reimporta pedindo cópia.
    destino.appendMessage({
      message_id: 'msg_local',
      session_id: seed.session.session_id,
      role: 'user',
      content: 'só nesta máquina',
      mentions: [],
      streaming: false,
      created_at: new Date().toISOString(),
      tool_call_ids: [],
      diff_proposal_id: null,
    });
    const out = importProjectBundle(destino, readProjectBundle(dest), {
      rootPath: destRoot,
      sessionResolutions: { [seed.session.session_id]: 'duplicate' },
      newSessionId: () => 'ses_copia',
    });

    expect(out.duplicatedSessions).toEqual(['ses_copia']);
    expect(destino.listSessions()).toHaveLength(2);
    // A local ficou intacta, com a mensagem que só existe aqui.
    expect(destino.getMessages(seed.session.session_id)).toHaveLength(3);
    // A cópia tem as mensagens do pacote, reancoradas no id novo.
    const copia = destino.getMessages('ses_copia');
    expect(copia).toHaveLength(2);
    expect(copia.every((m) => m.session_id === 'ses_copia')).toBe(true);
    expect(destino.getSession('ses_copia')!.title).toBe('Análise inicial (importado)');
  });

  it('preserva as políticas locais por padrão e as adota só com overwrite', () => {
    const seed = seedCase();
    const dest = join(tempDir('pleiades-out-'), 'caso');
    exportTo(seed, dest);

    const destino = machine();
    const destRoot = tempDir('pleiades-destino-');
    const data = readProjectBundle(dest);
    importProjectBundle(destino, data, { rootPath: destRoot });

    // Endurece a política nesta máquina; o pacote continua com a antiga.
    destino.updateProject(seed.project.project_id, { write_policy: 'denied', network_policy: 'blocked' });
    const diff = projectPolicyDifferences(destino.getProject(seed.project.project_id)!, data.project);
    expect(diff.map((d) => d.field)).toEqual(['write_policy']);
    expect(diff[0]).toMatchObject({ local: 'denied', bundle: 'approval' });

    // Default (`skip`): a governança local sobrevive à reimportação.
    importProjectBundle(destino, data, { rootPath: destRoot });
    expect(destino.getProject(seed.project.project_id)!.write_policy).toBe('denied');

    // `overwrite`: ato explícito, e só então o pacote manda.
    importProjectBundle(destino, data, { rootPath: destRoot, projectResolution: 'overwrite' });
    expect(destino.getProject(seed.project.project_id)!.write_policy).toBe('approval');
  });

  it('pular uma sessão preserva o que está local', () => {
    const seed = seedCase();
    const dest = join(tempDir('pleiades-out-'), 'caso');
    exportTo(seed, dest);

    const destino = machine();
    const data = readProjectBundle(dest);
    const out = importProjectBundle(destino, data, {
      rootPath: tempDir('pleiades-destino-'),
      sessionResolutions: { [seed.session.session_id]: 'skip' },
    });

    expect(out.importedSessions).toEqual([]);
    expect(out.skippedSessions).toEqual([seed.session.session_id]);
    expect(destino.listSessions()).toHaveLength(0);
  });
  it('importa e move o projeto existente para o Workspace ativo', () => {
    const seed = seedCase();
    const dest = join(tempDir('pleiades-out-'), 'caso');
    exportTo(seed, dest);

    const cyber = seed.store.createWorkspace({ name: 'Cyber' });
    seed.store.setActiveWorkspace(cyber.workspace_id);
    const data = readProjectBundle(dest);
    const out = importProjectBundle(seed.store, data, {
      rootPath: tempDir('pleiades-cyber-'),
      targetWorkspaceId: seed.store.activeWorkspaceId(),
    });

    expect(out.project.workspace_id).toBe(cyber.workspace_id);
    expect(seed.store.listProjects().map((p) => p.project_id)).toContain(seed.project.project_id);
    expect(seed.store.listSessions().map((s) => s.session_id)).toContain(seed.session.session_id);

    seed.store.setActiveWorkspace('default');
    expect(seed.store.listProjects().map((p) => p.project_id)).not.toContain(seed.project.project_id);
    expect(seed.store.listSessions().map((s) => s.session_id)).not.toContain(seed.session.session_id);
  });
});

describe('avisos e recusas', () => {
  it('avisa sobre memória do Pi, sigilo, fontes ausentes e rotinas', () => {
    const seed = seedCase();
    const dest = join(tempDir('pleiades-out-'), 'caso');
    exportTo(seed, dest);
    const data = readProjectBundle(dest);

    const avisos = importWarnings(data, false).join(' | ');
    expect(avisos).toContain('memória de trabalho do agente');
    expect(avisos).toContain('sigilo estrito');
    expect(avisos).toContain('fonte(s) de dados');
    expect(avisos).toContain('rotina(s) chegam desabilitadas');
    expect(importWarnings(data, true).join(' | ')).toContain('atualizá-lo, não duplicá-lo');
  });

  it('recusa pasta que não é pacote, com mensagem acionável', () => {
    const vazia = tempDir('pleiades-vazia-');
    expect(() => readProjectBundle(vazia)).toThrow(new RegExp(PROJECT_BUNDLE_MANIFEST_FILE));
  });

  it('recusa manifesto de formato desconhecido sem tocar em nada', () => {
    const dir = tempDir('pleiades-falso-');
    writeFileSync(join(dir, PROJECT_BUNDLE_MANIFEST_FILE), JSON.stringify({ format: 'outro', version: 1 }), 'utf8');
    expect(() => readProjectBundle(dir)).toThrow(/pacote de projeto do PLEIADES/);
  });

  it('não sobrescreve pasta de destino que já tem conteúdo', () => {
    const seed = seedCase();
    const dest = tempDir('pleiades-ocupada-');
    writeFileSync(join(dest, 'algo.txt'), 'x', 'utf8');
    expect(() => exportTo(seed, dest)).toThrow(/já existe e não está vazia/);
  });
});
