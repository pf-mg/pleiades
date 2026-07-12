import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterAll, describe, expect, it } from 'vitest';
import { hashPackageDir } from './json-store';

const roots: string[] = [];
function makePackage(files: Record<string, string>): string {
  const dir = mkdtempSync(join(tmpdir(), 'pleiades-hash-'));
  roots.push(dir);
  for (const [rel, content] of Object.entries(files)) {
    const abs = join(dir, rel);
    mkdirSync(join(abs, '..'), { recursive: true });
    writeFileSync(abs, content, 'utf8');
  }
  return dir;
}

afterAll(() => {
  for (const dir of roots) rmSync(dir, { recursive: true, force: true });
});

describe('hashPackageDir (F7 Fase 3 — selo de origem)', () => {
  it('é determinístico para o mesmo conteúdo em pastas diferentes', () => {
    const files = { 'tool.json': '{"name":"x"}', 'run.py': 'print(1)', 'sub/README.md': 'doc' };
    expect(hashPackageDir(makePackage(files))).toBe(hashPackageDir(makePackage(files)));
  });

  it('muda quando o conteúdo de um arquivo muda', () => {
    const a = hashPackageDir(makePackage({ 'tool.json': '{"v":1}' }));
    const b = hashPackageDir(makePackage({ 'tool.json': '{"v":2}' }));
    expect(a).not.toBe(b);
  });

  it('muda quando um arquivo é renomeado (caminho participa do hash)', () => {
    const a = hashPackageDir(makePackage({ 'run.py': 'x' }));
    const b = hashPackageDir(makePackage({ 'main.py': 'x' }));
    expect(a).not.toBe(b);
  });

  it('não lança em diretório inexistente (hash do vazio)', () => {
    expect(() => hashPackageDir(join(tmpdir(), 'nao-existe-pleiades'))).not.toThrow();
  });
});
