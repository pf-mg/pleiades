import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { dirname, extname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { buildOkfCatalogBlock } from '../../../../../packages/contracts/src/index.ts';
import { readKnowledgeCatalog } from '../../../../../packages/project-store/src/fs-workspace.ts';

const HERE = dirname(fileURLToPath(import.meta.url));
const WIKI = resolve(HERE, '../workspace-knowledge/ctf-operacional');

function markdownFiles(dir) {
  return readdirSync(dir, { withFileTypes: true })
    .flatMap((entry) => {
      const path = join(dir, entry.name);
      return entry.isDirectory() ? markdownFiles(path) : extname(entry.name) === '.md' ? [path] : [];
    })
    .sort();
}

function frontmatter(text) {
  const match = text.match(/^---\n([\s\S]*?)\n---\n/);
  if (!match) return null;
  return Object.fromEntries(match[1].split('\n').flatMap((line) => {
    const separator = line.indexOf(':');
    return separator < 0 ? [] : [[line.slice(0, separator).trim(), line.slice(separator + 1).trim()]];
  }));
}

describe('wiki OKF Operações Cyber — CTF', () => {
  const files = markdownFiles(WIKI);

  it('oferece uma base substancial e um sumário OKF na raiz', () => {
    expect(existsSync(join(WIKI, 'index.md'))).toBe(true);
    expect(files.length).toBeGreaterThanOrEqual(29);
    expect(readFileSync(join(WIKI, 'index.md'), 'utf8')).toContain('okf_version: "0.1"');
  });

  it('mantém frontmatter catalogável em todas as páginas', () => {
    for (const file of files) {
      const metadata = frontmatter(readFileSync(file, 'utf8'));
      expect(metadata, relative(WIKI, file)).not.toBeNull();
      expect(metadata.title, relative(WIKI, file)).toBeTruthy();
      expect(metadata.description, relative(WIKI, file)).toBeTruthy();
      expect(metadata.tags, relative(WIKI, file)).toBeTruthy();
    }
  });

  it('entra inteira no catálogo real de uma wiki de Workspace', () => {
    const knowledgeRoot = resolve(WIKI, '..');
    const catalog = readKnowledgeCatalog(knowledgeRoot, 'ctf-operacional');
    const block = buildOkfCatalogBlock([{
      name: 'Operações Cyber — CTF',
      root_relative_path: 'ctf-operacional',
      scope: 'workspace',
      address_prefix: '/tmp/workspace/knowledge/ctf-operacional',
      ...catalog,
    }]);

    expect(catalog.entries).toHaveLength(files.length);
    expect(catalog.over_limit).toBe(false);
    expect(catalog.entries.every((entry) => entry.description && entry.tags.length > 0)).toBe(true);
    expect(block.catalogados).toEqual(['ctf-operacional']);
    expect(block.text).toContain('wiki do ambiente');
    expect(block.text.length).toBeLessThan(20_000);
  });

  it('não contém links Markdown internos quebrados', () => {
    for (const file of files) {
      const text = readFileSync(file, 'utf8');
      for (const match of text.matchAll(/\[[^\]]+\]\(([^)]+)\)/g)) {
        const target = match[1].split('#')[0].trim();
        if (!target || /^[a-z][a-z0-9+.-]*:/i.test(target)) continue;
        expect(existsSync(resolve(dirname(file), decodeURIComponent(target))), `${relative(WIKI, file)} -> ${target}`).toBe(true);
      }
    }
  });

  it('usa casos sintéticos sem incorporar respostas reais do DSC7', () => {
    const corpus = files.map((file) => readFileSync(file, 'utf8')).join('\n');
    expect(corpus).not.toMatch(/DSC7\{/);
    expect(corpus).toContain('LAB{workspace_okf}');
    expect(corpus).toContain('Nenhuma flag, senha, endereço de vítima ou resposta real');
  });
});
