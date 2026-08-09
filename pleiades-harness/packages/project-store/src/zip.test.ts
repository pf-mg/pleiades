import { execFileSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterAll, describe, expect, it } from 'vitest';
import { buildZip, crc32, extractZip, normalizeZipPath, readZip, zipEntriesFromDir } from './zip';

const roots: string[] = [];
function tempDir(): string {
  const dir = mkdtempSync(join(tmpdir(), 'pleiades-zip-'));
  roots.push(dir);
  return dir;
}

function makeTree(files: Record<string, string>): string {
  const dir = tempDir();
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

describe('crc32', () => {
  it('bate com o vetor conhecido de "123456789"', () => {
    expect(crc32(Buffer.from('123456789'))).toBe(0xcbf43926);
  });

  it('é 0 para entrada vazia', () => {
    expect(crc32(Buffer.alloc(0))).toBe(0);
  });
});

describe('normalizeZipPath', () => {
  it('converte separador do Windows', () => {
    expect(normalizeZipPath('skills\\minha-skill\\SKILL.md')).toBe('skills/minha-skill/SKILL.md');
  });

  it('rejeita travessia por ".."', () => {
    expect(() => normalizeZipPath('../fora.txt')).toThrow('".."');
    expect(() => normalizeZipPath('skills/../../fora.txt')).toThrow('".."');
  });

  it('rejeita caminho absoluto com drive letter', () => {
    expect(() => normalizeZipPath('C:/Windows/system32/x.dll')).toThrow('absoluto');
  });

  it('remove barra inicial em vez de tratar como absoluto', () => {
    expect(normalizeZipPath('/bundle.json')).toBe('bundle.json');
  });
});

describe('round-trip buildZip/readZip', () => {
  it('preserva conteúdo, inclusive binário e UTF-8 no nome', () => {
    const entries = [
      { path: 'bundle.json', data: Buffer.from('{"format":"pleiades-resource-bundle"}', 'utf8') },
      { path: 'skills/análise-pericial/SKILL.md', data: Buffer.from('# Análise\nacentuação', 'utf8') },
      { path: 'tools/x/bin.dat', data: Buffer.from([0, 1, 2, 255, 254, 0, 0, 7]) },
    ];
    const round = readZip(buildZip(entries));
    expect(round.map((e) => e.path).sort()).toEqual(entries.map((e) => e.path).sort());
    for (const original of entries) {
      const found = round.find((e) => e.path === original.path);
      expect(found?.data.equals(original.data)).toBe(true);
    }
  });

  it('mantém arquivo incompressível intacto (cai para "stored")', () => {
    // Bytes pseudo-aleatórios não deflacionam: o writer deve guardar sem comprimir.
    const data = Buffer.from(Array.from({ length: 4096 }, (_, i) => (i * 2654435761) % 256));
    const [entry] = readZip(buildZip([{ path: 'ruido.bin', data }]));
    expect(entry?.data.equals(data)).toBe(true);
  });

  it('produz bytes idênticos para o mesmo conteúdo (reprodutível)', () => {
    const entries = [{ path: 'a.txt', data: Buffer.from('mesmo conteúdo') }];
    expect(buildZip(entries).equals(buildZip(entries))).toBe(true);
  });

  it('lida com arquivo vazio', () => {
    const [entry] = readZip(buildZip([{ path: 'vazio.txt', data: Buffer.alloc(0) }]));
    expect(entry?.data.length).toBe(0);
  });

  it('rejeita um arquivo que não é zip', () => {
    expect(() => readZip(Buffer.from('isto não é um zip'))).toThrow('não é um .zip válido');
  });

  it('aplica limite ao tamanho expandido antes de inflar o conteúdo', () => {
    const zip = buildZip([{ path: 'grande.txt', data: Buffer.alloc(4096, 65) }]);
    expect(() => readZip(zip, { maxUncompressedBytes: 1024 })).toThrow('conteúdo expandido');
  });
});

describe('zipEntriesFromDir', () => {
  it('percorre subpastas e aplica o prefixo', () => {
    const dir = makeTree({ 'tool.json': '{}', 'sub/run.py': 'print(1)' });
    const entries = zipEntriesFromDir(dir, 'tools/minha');
    expect(entries.map((e) => e.path)).toEqual(['tools/minha/sub/run.py', 'tools/minha/tool.json']);
  });

  it('devolve lista vazia para pasta inexistente', () => {
    expect(zipEntriesFromDir(join(tmpdir(), 'pleiades-nao-existe'))).toEqual([]);
  });
});

describe('extractZip', () => {
  it('recria a árvore no destino', () => {
    const dest = tempDir();
    extractZip(
      [
        { path: 'bundle.json', data: Buffer.from('{}') },
        { path: 'skills/s/SKILL.md', data: Buffer.from('# s') },
      ],
      dest,
    );
    expect(readFileSync(join(dest, 'skills/s/SKILL.md'), 'utf8')).toBe('# s');
  });

  it('bloqueia zip-slip antes de escrever qualquer byte', () => {
    const dest = tempDir();
    expect(() => extractZip([{ path: '../escapou.txt', data: Buffer.from('x') }], dest)).toThrow();
  });
});

describe('interoperabilidade com o unzip do sistema', () => {
  const hasUnzip = (): boolean => {
    try {
      execFileSync('unzip', ['-v'], { stdio: 'pipe' });
      return true;
    } catch {
      return false;
    }
  };

  it.skipIf(!hasUnzip())('um zip nosso é lido pelo unzip do SO', () => {
    const dir = tempDir();
    const file = join(dir, 'kit.zip');
    writeFileSync(
      file,
      buildZip([
        { path: 'bundle.json', data: Buffer.from('{"format":"pleiades-resource-bundle"}') },
        { path: 'skills/s/SKILL.md', data: Buffer.from('# skill de teste com acentuação') },
      ]),
    );
    const out = tempDir();
    execFileSync('unzip', ['-q', file, '-d', out], { stdio: 'pipe' });
    expect(readFileSync(join(out, 'skills/s/SKILL.md'), 'utf8')).toContain('acentuação');
  });
});
