import { describe, expect, it } from 'vitest';
import {
  BATCH_ITEM_FILE_TOKEN,
  type BatchRunItem,
  batchOutputPath,
  buildBatchItemPrompt,
  buildBatchSummaryTexts,
  effectiveConcurrency,
  globToRegExp,
  MAX_ROUTINE_CONCURRENCY,
  Routine,
  PromptTemplate,
  resolveBatchInputFiles,
  type WorkspaceFile,
} from './index';

const file = (rel: string): WorkspaceFile => ({
  file_id: rel,
  name: rel.split('/').pop() ?? rel,
  relative_path: rel,
  kind: 'file',
  size_bytes: 1,
});

const tree: WorkspaceFile[] = [
  {
    file_id: 'docs',
    name: 'documentos',
    relative_path: 'documentos',
    kind: 'dir',
    size_bytes: null,
    children: [file('documentos/a.pdf'), file('documentos/b.PDF'), file('documentos/nota.txt')],
  },
  file('raiz.md'),
];

describe('globToRegExp', () => {
  it('casa * e ? sem atravessar diretórios', () => {
    expect(globToRegExp('*.pdf').test('a.pdf')).toBe(true);
    expect(globToRegExp('*.pdf').test('a.PDF')).toBe(true); // case-insensitive
    expect(globToRegExp('*.pdf').test('sub/a.pdf')).toBe(false);
    expect(globToRegExp('a?.md').test('a1.md')).toBe(true);
    expect(globToRegExp('').test('qualquer')).toBe(true); // vazio = tudo
  });
});

describe('resolveBatchInputFiles', () => {
  it('resolve pasta + glob apenas no nível da pasta', () => {
    expect(resolveBatchInputFiles(tree, { kind: 'folder', relative_path: 'documentos', glob: '*.pdf' })).toEqual([
      'documentos/a.pdf',
      'documentos/b.PDF',
    ]);
  });
  it('pasta vazia = raiz do workspace', () => {
    expect(resolveBatchInputFiles(tree, { kind: 'folder', relative_path: '', glob: '*' })).toEqual(['raiz.md']);
  });
  it('seleção explícita passa direto', () => {
    expect(resolveBatchInputFiles(tree, { kind: 'files', relative_paths: ['x.pdf'] })).toEqual(['x.pdf']);
  });
});

describe('buildBatchItemPrompt', () => {
  const template = PromptTemplate.parse({
    template_id: 'tpl_x',
    title: 'Classificar',
    body: 'Classifique {{arquivo}} nas categorias {{categorias}}.',
    fields: [
      { name: 'arquivo', label: 'Arquivo', type: 'workspace_file' },
      { name: 'categorias', label: 'Categorias', type: 'text', default_value: 'a, b' },
    ],
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  });

  it('renderiza template com token do item e anexa o arquivo como menção', () => {
    const { content, mentions } = buildBatchItemPrompt(
      { kind: 'prompt_template', template_id: 'tpl_x', input_mapping: { arquivo: BATCH_ITEM_FILE_TOKEN } },
      template,
      'documentos/a.pdf',
    );
    expect(content).toBe('Classifique @documentos/a.pdf nas categorias a, b.');
    expect(mentions).toHaveLength(1);
    expect(mentions[0]).toMatchObject({ relative_path: 'documentos/a.pdf', attach: true });
  });

  it('substitui o token no task_prompt da persona', () => {
    const { content } = buildBatchItemPrompt(
      { kind: 'persona_task', persona_id: 'p1', task_prompt: `Classifique ${BATCH_ITEM_FILE_TOKEN}.` },
      null,
      'x.pdf',
    );
    expect(content).toBe('Classifique @x.pdf.');
  });

  it('falha se o template não existe mais', () => {
    expect(() =>
      buildBatchItemPrompt({ kind: 'prompt_template', template_id: 'sumiu', input_mapping: {} }, null, 'x.pdf'),
    ).toThrow(/Template/);
  });
});

describe('batchOutputPath (saída em arquivo)', () => {
  it('folder null = ao lado do arquivo de entrada', () => {
    expect(batchOutputPath('docs/S38932.xml', { kind: 'file', suffix: '.txt', folder: null, on_existing: 'skip' })).toBe(
      'docs/S38932.xml.txt',
    );
    expect(batchOutputPath('raiz.xml', { kind: 'file', suffix: '.txt', folder: null, on_existing: 'skip' })).toBe(
      'raiz.xml.txt',
    );
  });
  it('folder definido redireciona mantendo o nome', () => {
    expect(
      batchOutputPath('docs/S38932.xml', { kind: 'file', suffix: '.md', folder: 'resultados', on_existing: 'skip' }),
    ).toBe('resultados/S38932.xml.md');
  });
});

describe('buildBatchSummaryTexts', () => {
  const output = { kind: 'file' as const, suffix: '.txt', folder: null, on_existing: 'skip' as const };
  const item = (n: number, status: BatchRunItem['status'], error: string | null = null): BatchRunItem => ({
    item_id: `i${n}`,
    run_id: 'r1',
    input_ref: `docs/f${n}.xml`,
    session_id: null,
    status,
    error,
    summary: '',
    output_path: status === 'succeeded' ? `docs/f${n}.xml.txt` : null,
  });

  it('trunca a lista de gerados mas lista TODOS os erros', () => {
    const items = [
      ...Array.from({ length: 25 }, (_, i) => item(i, 'succeeded')),
      item(90, 'failed', 'timeout'),
      item(91, 'failed', 'arquivo corrompido'),
    ];
    const { user, assistant } = buildBatchSummaryTexts(
      'Triagem',
      'template "X"',
      { kind: 'folder', relative_path: 'docs', glob: '*.xml' },
      items,
      output,
      20,
    );
    expect(user).toContain('Triagem');
    expect(assistant).toContain('… e mais 5 arquivo(s)');
    expect(assistant).toContain('docs/f90.xml` — timeout');
    expect(assistant).toContain('docs/f91.xml` — arquivo corrompido');
    expect(assistant).toContain('**25** de 27');
  });
});

describe('effectiveConcurrency', () => {
  it('trata rotina/run gravados antes do campo como serial', () => {
    // As leituras do store não passam por `parse`, então o default do schema não alcança
    // registros antigos: quem garante o 1 é este normalizador.
    expect(effectiveConcurrency(undefined)).toBe(1);
    expect(effectiveConcurrency(null)).toBe(1);
  });

  it('aplica o teto e o piso fora da UI', () => {
    expect(effectiveConcurrency(4)).toBe(4);
    expect(effectiveConcurrency(MAX_ROUTINE_CONCURRENCY)).toBe(MAX_ROUTINE_CONCURRENCY);
    expect(effectiveConcurrency(999)).toBe(MAX_ROUTINE_CONCURRENCY);
    expect(effectiveConcurrency(0)).toBe(1);
    expect(effectiveConcurrency(-3)).toBe(1);
  });

  it('não confia em número quebrado', () => {
    expect(effectiveConcurrency(2.7)).toBe(2);
    expect(effectiveConcurrency(Number.NaN)).toBe(1);
    expect(effectiveConcurrency(Number.POSITIVE_INFINITY)).toBe(1);
  });
});

describe('max_concurrency nos contratos', () => {
  const baseRoutine = {
    routine_id: 'rtn_1',
    name: 'Triagem',
    project_id: 'prj_1',
    action: { kind: 'persona_task' as const, persona_id: 'per_1', task_prompt: 'classifique $item.file' },
    inference_route: 'local_only' as const,
    created_at: '2026-08-06T00:00:00.000Z',
    updated_at: '2026-08-06T00:00:00.000Z',
  };

  it('rotina sem o campo nasce serial (retrocompatibilidade)', () => {
    expect(Routine.parse(baseRoutine).max_concurrency).toBe(1);
  });

  it('valor fora da faixa num pacote importado degrada para serial em vez de invalidar a rotina', () => {
    // F17: o import faz safeParse e DESCARTA o que não valida — perder a rotina inteira
    // por causa do paralelismo seria pior que perder o paralelismo.
    const parsed = Routine.safeParse({ ...baseRoutine, max_concurrency: 999 });
    expect(parsed.success).toBe(true);
    expect(parsed.success && parsed.data.max_concurrency).toBe(1);
  });
});
