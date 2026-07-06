import { describe, expect, it } from 'vitest';
import {
  BATCH_ITEM_FILE_TOKEN,
  buildBatchItemPrompt,
  globToRegExp,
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
