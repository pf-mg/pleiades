import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterAll, describe, expect, it } from 'vitest';
import { createKnowledgeSkeleton, inspectKnowledgeDir, listFolderFileNames } from './fs-workspace';

const root = fs.mkdtempSync(path.join(os.tmpdir(), 'pleiades-batch-'));
afterAll(() => fs.rmSync(root, { recursive: true, force: true }));

describe('listFolderFileNames (resolvedor de lotes F6)', () => {
  it('lista TODOS os arquivos da pasta, além do corte de exibição (MAX_PER_DIR)', () => {
    const dir = path.join(root, 'entrada');
    fs.mkdirSync(dir);
    for (let i = 0; i < 190; i++) fs.writeFileSync(path.join(dir, `doc-${String(i).padStart(3, '0')}.xml`), '<x/>');
    fs.mkdirSync(path.join(dir, 'outros_arquivos'));
    fs.writeFileSync(path.join(dir, '.oculto'), '');
    const names = listFolderFileNames(root, 'entrada');
    expect(names).toHaveLength(190); // subpasta e ocultos não contam
    expect(names[0]).toBe('doc-000.xml');
  });

  it('pasta vazia no argumento = raiz do workspace', () => {
    fs.writeFileSync(path.join(root, 'raiz.txt'), '');
    expect(listFolderFileNames(root, '')).toContain('raiz.txt');
  });

  it('recusa pastas fora do workspace', () => {
    expect(() => listFolderFileNames(root, '../fora')).toThrow(/fora do workspace/);
  });

  it('erro acionável para pasta inexistente', () => {
    expect(() => listFolderFileNames(root, 'nao_existe')).toThrow(/não encontrada/);
  });
});

describe('inspectKnowledgeDir (validação mínima de wiki OKF — F3 D6)', () => {
  it('valida wiki com index.md e conta as páginas .md recursivamente', () => {
    const wiki = path.join(root, 'docs', 'wiki');
    fs.mkdirSync(path.join(wiki, 'normas'), { recursive: true });
    fs.writeFileSync(path.join(wiki, 'index.md'), '# Sumário');
    fs.writeFileSync(path.join(wiki, 'log.md'), '');
    fs.writeFileSync(path.join(wiki, 'normas', 'lei-x.md'), '');
    fs.writeFileSync(path.join(wiki, 'normas', 'anexo.pdf'), '');
    const info = inspectKnowledgeDir(root, 'docs/wiki');
    expect(info.ok).toBe(true);
    expect(info.has_index).toBe(true);
    expect(info.doc_count).toBe(3);
  });

  it('reporta ausência de index.md sem falhar (a mensagem é do chamador)', () => {
    const dir = path.join(root, 'conhecimento');
    fs.mkdirSync(dir);
    fs.writeFileSync(path.join(dir, 'nota.md'), '');
    const info = inspectKnowledgeDir(root, 'conhecimento');
    expect(info.ok).toBe(true);
    expect(info.has_index).toBe(false);
    expect(info.doc_count).toBe(1);
  });

  it('recusa raiz do projeto, pasta externa e pasta inexistente', () => {
    expect(inspectKnowledgeDir(root, '').ok).toBe(false);
    expect(inspectKnowledgeDir(root, '../fora').reason).toMatch(/fora do workspace/);
    expect(inspectKnowledgeDir(root, 'sem_pasta').reason).toMatch(/não encontrada/);
  });

  it('aceita pasta oculta como .llm-wiki na raiz da wiki', () => {
    const dir = path.join(root, '.llm-wiki');
    fs.mkdirSync(dir);
    fs.writeFileSync(path.join(dir, 'index.md'), '# Wiki');
    const info = inspectKnowledgeDir(root, '.llm-wiki');
    expect(info.ok).toBe(true);
    expect(info.has_index).toBe(true);
  });

  it('cria esqueleto com pasta e index.md quando solicitado', () => {
    createKnowledgeSkeleton(root, 'docs/nova-wiki', 'Nova Wiki');
    const indexPath = path.join(root, 'docs', 'nova-wiki', 'index.md');
    expect(fs.readFileSync(indexPath, 'utf8')).toContain('# Nova Wiki');
    const info = inspectKnowledgeDir(root, 'docs/nova-wiki');
    expect(info.ok).toBe(true);
    expect(info.has_index).toBe(true);
    expect(info.doc_count).toBe(1);
  });
});
