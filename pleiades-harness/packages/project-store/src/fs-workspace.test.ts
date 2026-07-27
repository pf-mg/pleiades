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
    expect(info.entry_file).toBe('index.md');
    expect(info.doc_count).toBe(3);
  });

  it('reporta ausência de sumário sem falhar (a mensagem é do chamador)', () => {
    const dir = path.join(root, 'conhecimento');
    fs.mkdirSync(dir);
    fs.writeFileSync(path.join(dir, 'nota.md'), '');
    const info = inspectKnowledgeDir(root, 'conhecimento');
    expect(info.ok).toBe(true);
    expect(info.entry_file).toBeNull();
    expect(info.doc_count).toBe(1);
  });

  it('detecta sumário de vault com outro nome (ex.: inicio.md do Obsidian)', () => {
    const dir = path.join(root, 'vault');
    fs.mkdirSync(dir);
    fs.writeFileSync(path.join(dir, 'inicio.md'), '# Início');
    fs.writeFileSync(path.join(dir, 'nota.md'), '');
    expect(inspectKnowledgeDir(root, 'vault').entry_file).toBe('inicio.md');
  });

  it('aceita sumário informado explicitamente e recusa nome inexistente', () => {
    const dir = path.join(root, 'vault2');
    fs.mkdirSync(dir);
    fs.writeFileSync(path.join(dir, 'MOC.md'), '# Mapa');
    expect(inspectKnowledgeDir(root, 'vault2', 'MOC.md').entry_file).toBe('MOC.md');
    expect(inspectKnowledgeDir(root, 'vault2', 'ausente.md').entry_file).toBeNull();
  });

  it('aceita a raiz do projeto como wiki (vault aberto como projeto)', () => {
    fs.writeFileSync(path.join(root, 'inicio.md'), '# Vault');
    for (const rel of ['', '.', './']) {
      const info = inspectKnowledgeDir(root, rel);
      expect(info.ok).toBe(true);
      expect(info.entry_file).toBe('inicio.md');
      expect(info.doc_count).toBeGreaterThan(0);
    }
  });

  it('recusa pasta externa e pasta inexistente', () => {
    expect(inspectKnowledgeDir(root, '../fora').reason).toMatch(/fora do workspace/);
    expect(inspectKnowledgeDir(root, 'sem_pasta').reason).toMatch(/não encontrada/);
  });

  it('aceita pasta oculta como .llm-wiki na raiz da wiki', () => {
    const dir = path.join(root, '.llm-wiki');
    fs.mkdirSync(dir);
    fs.writeFileSync(path.join(dir, 'index.md'), '# Wiki');
    const info = inspectKnowledgeDir(root, '.llm-wiki');
    expect(info.ok).toBe(true);
    expect(info.entry_file).toBe('index.md');
  });

  it('cria esqueleto com pasta e index.md quando solicitado', () => {
    expect(createKnowledgeSkeleton(root, 'docs/nova-wiki', 'Nova Wiki')).toBe('index.md');
    const indexPath = path.join(root, 'docs', 'nova-wiki', 'index.md');
    expect(fs.readFileSync(indexPath, 'utf8')).toContain('# Nova Wiki');
    const info = inspectKnowledgeDir(root, 'docs/nova-wiki');
    expect(info.ok).toBe(true);
    expect(info.entry_file).toBe('index.md');
    expect(info.doc_count).toBe(1);
  });

  it('cria o sumário com o nome pedido e preserva um já existente', () => {
    expect(createKnowledgeSkeleton(root, 'docs/wiki-br', 'Wiki BR', 'inicio.md')).toBe('inicio.md');
    expect(fs.existsSync(path.join(root, 'docs', 'wiki-br', 'inicio.md'))).toBe(true);
    // segunda chamada não sobrescreve nem cria um segundo sumário
    fs.writeFileSync(path.join(root, 'docs', 'wiki-br', 'inicio.md'), '# Editado');
    expect(createKnowledgeSkeleton(root, 'docs/wiki-br', 'Wiki BR', 'inicio.md')).toBe('inicio.md');
    expect(fs.readFileSync(path.join(root, 'docs', 'wiki-br', 'inicio.md'), 'utf8')).toBe('# Editado');
  });
});
