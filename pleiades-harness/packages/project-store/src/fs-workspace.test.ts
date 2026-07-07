import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterAll, describe, expect, it } from 'vitest';
import { listFolderFileNames } from './fs-workspace';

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
