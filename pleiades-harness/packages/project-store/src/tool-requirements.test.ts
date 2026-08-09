import { chmodSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterAll, describe, expect, it } from 'vitest';
import type { ToolManifest } from '@pleiades/contracts';
import { checkToolRequirements } from './tool-requirements';

function manifest(binaries: string[], pythonPackages: string[] = []): ToolManifest {
  return {
    name: 'teste',
    title: 'Teste',
    description: 'x',
    version: '0.0.0',
    parameters: { type: 'object' },
    execution: { kind: 'subprocess', command: ['true'], timeout_seconds: 5, output: 'text', path_arguments: [] },
    permissions: { filesystem: 'workspace_read', network: false, runs_external_binary: true },
    requirements: { binaries, python_packages: pythonPackages },
    config: {},
  };
}

// PATH fake com um único "binário" executável, para não depender da máquina.
const fakeBin = mkdtempSync(join(tmpdir(), 'pleiades-req-'));
writeFileSync(join(fakeBin, 'ferramenta_ok'), '#!/bin/sh\n');
chmodSync(join(fakeBin, 'ferramenta_ok'), 0o755);

afterAll(() => rmSync(fakeBin, { recursive: true, force: true }));

describe('checkToolRequirements', () => {
  it('encontra binário presente no PATH informado', () => {
    const result = checkToolRequirements(manifest(['ferramenta_ok']), fakeBin);
    expect(result).toEqual({ ok: true, issues: [] });
  });

  it('reporta binário ausente com dica acionável, sem lançar (RF-020)', () => {
    const result = checkToolRequirements(manifest(['python3', 'tesseract']), fakeBin);
    expect(result.ok).toBe(false);
    expect(result.issues).toHaveLength(2);
    expect(result.issues[0]).toContain('python3');
    expect(result.issues[0]).toContain('python.org');
    expect(result.issues[1]).toContain('tesseract');
  });

  it('sem python3, reporta pacotes python sem tentar importá-los (nem crashar)', () => {
    const result = checkToolRequirements(manifest([], ['pytesseract']), fakeBin);
    expect(result.ok).toBe(false);
    expect(result.issues.some((i) => i.includes('python3'))).toBe(true);
    expect(result.issues.some((i) => i.includes('pytesseract'))).toBe(false);
  });

  it('manifesto sem requisitos passa direto', () => {
    expect(checkToolRequirements(manifest([]), fakeBin)).toEqual({ ok: true, issues: [] });
  });

  it('diagnostica e resolve dependência gerenciada sem consultar o PATH', () => {
    const value = manifest([]);
    value.requirements.managed_dependencies = [{ id: 'yara-x', executable: 'yr', env: 'YARA_X_BIN' }];
    expect(checkToolRequirements(value, fakeBin).issues[0]).toContain('yara-x.yr');
    expect(checkToolRequirements(value, fakeBin, () => '/cache/yr')).toEqual({ ok: true, issues: [] });
  });
});
