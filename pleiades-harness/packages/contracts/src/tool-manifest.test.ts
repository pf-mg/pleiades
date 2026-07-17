import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { parseToolManifest } from './index';

const valid = {
  name: 'hash_arquivo',
  title: 'Hash de arquivo',
  description: 'Calcula o hash de um arquivo do workspace.',
  version: '1.0.0',
  parameters: {
    type: 'object',
    properties: { arquivo: { type: 'string' } },
    required: ['arquivo'],
  },
  execution: {
    kind: 'subprocess',
    command: ['python3', 'run.py'],
    timeout_seconds: 30,
    output: 'json',
    path_arguments: ['arquivo'],
  },
  permissions: { filesystem: 'workspace_read', network: false, runs_external_binary: true },
  requirements: { binaries: ['python3'], python_packages: [] },
};

describe('parseToolManifest', () => {
  it('valida os manifestos dos pacotes obsidian_* (fixtures vivas — F12 Fase 0)', () => {
    const toolsDir = join(__dirname, '..', '..', '..', 'docs', 'examples', 'tools');
    for (const pkg of ['obsidian_buscar_notas', 'obsidian_ler_nota', 'obsidian_links_pendentes']) {
      const manifest = parseToolManifest(readFileSync(join(toolsDir, pkg, 'tool.json'), 'utf8'));
      expect(manifest.name).toBe(pkg);
      expect(manifest.permissions.filesystem).toBe('none');
      expect(manifest.permissions.network).toBe(false);
      expect(manifest.config.vault?.required).toBe(true);
    }
  });

  it('aceita um manifesto válido e aplica defaults', () => {
    const manifest = parseToolManifest(JSON.stringify(valid));
    expect(manifest.name).toBe('hash_arquivo');
    expect(manifest.execution?.timeout_seconds).toBe(30);
  });

  it('aplica defaults de execution/permissions/requirements omitidos', () => {
    const minimal = {
      name: 'minima',
      title: 'Mínima',
      description: 'x',
      parameters: { type: 'object' },
      execution: { kind: 'subprocess', command: ['true'] },
    };
    const manifest = parseToolManifest(JSON.stringify(minimal));
    expect(manifest.version).toBe('0.0.0');
    expect(manifest.execution?.timeout_seconds).toBe(120);
    expect(manifest.execution?.output).toBe('json');
    expect(manifest.permissions.filesystem).toBe('workspace_read');
    expect(manifest.requirements.binaries).toEqual([]);
  });

  it('rejeita nome fora de [a-z0-9_]', () => {
    expect(() => parseToolManifest(JSON.stringify({ ...valid, name: 'Hash-Arquivo' }))).toThrow(/a-z0-9_/);
  });

  it('rejeita parameters que não é schema de objeto', () => {
    expect(() =>
      parseToolManifest(JSON.stringify({ ...valid, parameters: { type: 'string' } })),
    ).toThrow(/"type": "object"/);
  });

  it('rejeita JSON malformado com erro acionável', () => {
    expect(() => parseToolManifest('{ ferramenta:')).toThrow(/tool\.json não é JSON válido/);
  });

  it('aceita kind http como enum reservado', () => {
    const manifest = parseToolManifest(
      JSON.stringify({ ...valid, execution: { ...valid.execution, kind: 'http' } }),
    );
    expect(manifest.execution?.kind).toBe('http');
  });

  it('rejeita command vazio e timeout fora do limite', () => {
    expect(() =>
      parseToolManifest(JSON.stringify({ ...valid, execution: { ...valid.execution, command: [] } })),
    ).toThrow(/tool\.json inválido/);
    expect(() =>
      parseToolManifest(JSON.stringify({ ...valid, execution: { ...valid.execution, timeout_seconds: 3601 } })),
    ).toThrow(/tool\.json inválido/);
  });
});

describe('face applet (F13)', () => {
  const appletOnly = {
    name: 'triagem_entidades',
    title: 'Triagem de entidades',
    description: 'Revisa entidades extraídas com aprovação item a item.',
    version: '1.0.0',
    applet: { entry: 'applet/index.html' },
    permissions: { filesystem: 'workspace_read', network: false },
  };


  it('valida o manifesto do applet de exemplo (fixture viva — F13 Fase 1)', () => {
    const dir = join(__dirname, '..', '..', '..', 'docs', 'examples', 'applets', 'navegador_arquivos');
    const manifest = parseToolManifest(readFileSync(join(dir, 'tool.json'), 'utf8'));
    expect(manifest.name).toBe('navegador_arquivos');
    expect(manifest.execution).toBeUndefined();
    expect(manifest.applet?.entry).toBe('applet/index.html');
    expect(manifest.applet?.storage_quota_kb).toBe(8);
    expect(manifest.permissions.filesystem).toBe('workspace_write');
    expect(manifest.permissions.network).toBe(false);
  });

  it('aceita pacote só-applet (execution opcional) e aplica defaults do bloco', () => {
    const manifest = parseToolManifest(JSON.stringify(appletOnly));
    expect(manifest.execution).toBeUndefined();
    expect(manifest.applet?.entry).toBe('applet/index.html');
    expect(manifest.applet?.uses_tools).toEqual([]);
    expect(manifest.applet?.storage_quota_kb).toBe(64);
  });

  it('aceita pacote com as duas faces', () => {
    const manifest = parseToolManifest(
      JSON.stringify({ ...valid, applet: { entry: 'applet/index.html', uses_tools: ['hash_arquivo'] } }),
    );
    expect(manifest.execution?.kind).toBe('subprocess');
    expect(manifest.applet?.uses_tools).toEqual(['hash_arquivo']);
  });

  it('rejeita pacote sem nenhuma face', () => {
    const semFace = { ...appletOnly } as Record<string, unknown>;
    delete semFace.applet;
    expect(() => parseToolManifest(JSON.stringify(semFace))).toThrow(/pelo menos uma face/);
  });

  it('rejeita applet puro com network: true', () => {
    expect(() =>
      parseToolManifest(
        JSON.stringify({ ...appletOnly, permissions: { filesystem: 'none', network: true } }),
      ),
    ).toThrow(/network/);
  });

  it('rejeita entry que tenta escapar da pasta do pacote', () => {
    for (const entry of ['../fora/index.html', '/abs/index.html', 'applet/../../x.html']) {
      expect(() => parseToolManifest(JSON.stringify({ ...appletOnly, applet: { entry } }))).toThrow(
        /applet\.entry/,
      );
    }
  });

  it('rejeita uses_tools com nome inválido e quota acima do teto', () => {
    expect(() =>
      parseToolManifest(
        JSON.stringify({ ...appletOnly, applet: { entry: 'a.html', uses_tools: ['Maiuscula'] } }),
      ),
    ).toThrow(/tool\.json inválido/);
    expect(() =>
      parseToolManifest(
        JSON.stringify({ ...appletOnly, applet: { entry: 'a.html', storage_quota_kb: 2048 } }),
      ),
    ).toThrow(/tool\.json inválido/);
  });

  it('exige purpose quando o bloco inference está presente', () => {
    expect(() =>
      parseToolManifest(
        JSON.stringify({ ...appletOnly, applet: { entry: 'a.html', inference: {} } }),
      ),
    ).toThrow(/tool\.json inválido/);
  });
});
