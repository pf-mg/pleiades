/**
 * Checagem barata de atualizações (F18 §4).
 *
 * Tudo que sai da máquina — registro npm e `git ls-remote` — entra injetado, então os testes
 * não tocam a rede. O disco é real só onde a checagem depende dele de verdade: a origem de
 * pasta, cuja existência precisa ser verificada antes do hash.
 */
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { PiRuntimeUpdateInfo, SkillPackage } from '@pleiades/contracts';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { type UpdateCheckDeps, buildUpdatesReport, checkSkillUpdate, parseNpmSpec, piEntry } from './resourceUpdates';

const dirs: string[] = [];

afterEach(() => {
  for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true });
});

function tempDir(): string {
  const dir = mkdtempSync(join(tmpdir(), 'pleiades-updates-'));
  dirs.push(dir);
  writeFileSync(join(dir, 'SKILL.md'), '---\nname: exemplo\n---\n', 'utf8');
  return dir;
}

function skill(patch: Partial<SkillPackage> = {}): SkillPackage {
  return {
    skill_package_id: 'sk_exemplo',
    name: 'exemplo',
    version: '1.0.0',
    kind: 'skill',
    origin: 'local',
    install_path: '/tmp/instalada',
    enabled: true,
    hash: 'hash-instalado',
    signature_status: 'unsigned',
    declared_permissions: [],
    installed_at: '2026-08-01T00:00:00.000Z',
    updated_at: '2026-08-01T00:00:00.000Z',
    ...patch,
  };
}

function deps(patch: Partial<UpdateCheckDeps> = {}): UpdateCheckDeps {
  return {
    npmVersion: vi.fn(async () => '1.0.0'),
    remoteCommit: vi.fn(async () => 'a'.repeat(40)),
    hashDir: vi.fn(() => 'hash-instalado'),
    now: () => '2026-08-08T12:00:00.000Z',
    ...patch,
  };
}

describe('parseNpmSpec', () => {
  it('separa nome e spec, e não confunde o @ de escopo com separador', () => {
    expect(parseNpmSpec('pacote')).toEqual({ name: 'pacote', spec: null });
    expect(parseNpmSpec('pacote@1.2.3')).toEqual({ name: 'pacote', spec: '1.2.3' });
    expect(parseNpmSpec('@escopo/pacote')).toEqual({ name: '@escopo/pacote', spec: null });
    expect(parseNpmSpec('@escopo/pacote@next')).toEqual({ name: '@escopo/pacote', spec: 'next' });
  });
});

describe('origem de pasta', () => {
  it('conteúdo idêntico ao instalado fica em dia', async () => {
    const src = tempDir();
    const entry = await checkSkillUpdate(
      skill({ source: { kind: 'folder', location: src } }),
      deps({ hashDir: () => 'hash-instalado' }),
    );
    expect(entry.status).toBe('up_to_date');
  });

  it('conteúdo divergente vira atualização disponível', async () => {
    const src = tempDir();
    const entry = await checkSkillUpdate(
      skill({ source: { kind: 'folder', location: src } }),
      deps({ hashDir: () => 'hash-diferente' }),
    );
    expect(entry.status).toBe('update_available');
  });

  /**
   * O falso positivo mais caro possível: `hashPackageDir` de pasta ausente devolve o hash do
   * vazio em vez de lançar, então sem a checagem de existência uma origem apagada apareceria
   * como "atualização disponível" — e atualizar a partir dela destruiria a instalação boa.
   */
  it('pasta de origem apagada é falha de checagem, nunca atualização disponível', async () => {
    const entry = await checkSkillUpdate(
      skill({ source: { kind: 'folder', location: join(tmpdir(), 'pleiades-nao-existe-xyz') } }),
      deps({ hashDir: () => 'hash-do-vazio' }),
    );
    expect(entry.status).toBe('check_failed');
    expect(entry.detail).toContain('não encontrada');
  });

  it('instalação sem hash registrado não tem com o que comparar', async () => {
    const src = tempDir();
    const entry = await checkSkillUpdate(skill({ hash: '', source: { kind: 'folder', location: src } }), deps());
    expect(entry.status).toBe('check_failed');
    expect(entry.detail).toContain('hash');
  });
});

describe('origem npm', () => {
  it('versão exata na origem é "fixada", não problema', async () => {
    const entry = await checkSkillUpdate(skill({ source: { kind: 'npm', location: 'pacote@1.4.2' } }), deps());
    expect(entry.status).toBe('pinned');
    expect(entry.available_version).toBe('1.4.2');
  });

  it('faixa de versão é recusada com motivo, sem chamar o registro', async () => {
    const d = deps();
    const entry = await checkSkillUpdate(skill({ source: { kind: 'npm', location: 'pacote@^1.0.0' } }), d);
    expect(entry.status).toBe('check_failed');
    expect(entry.detail).toContain('faixa de versão');
    expect(d.npmVersion).not.toHaveBeenCalled();
  });

  it('versão publicada mais nova vira atualização disponível', async () => {
    const entry = await checkSkillUpdate(
      skill({ version: '1.0.0', source: { kind: 'npm', location: 'pacote' } }),
      deps({ npmVersion: async () => '2.0.0' }),
    );
    expect(entry.status).toBe('update_available');
    expect(entry.available_version).toBe('2.0.0');
  });

  it('mesma versão publicada fica em dia', async () => {
    const entry = await checkSkillUpdate(
      skill({ version: '2.0.0', source: { kind: 'npm', location: 'pacote' } }),
      deps({ npmVersion: async () => '2.0.0' }),
    );
    expect(entry.status).toBe('up_to_date');
  });

  it('tag de distribuição é consultada como tag', async () => {
    const npmVersion = vi.fn(async () => '3.0.0-beta.1');
    await checkSkillUpdate(skill({ source: { kind: 'npm', location: '@escopo/pacote@next' } }), deps({ npmVersion }));
    expect(npmVersion).toHaveBeenCalledWith('@escopo/pacote', 'next');
  });

  it('registro fora do ar vira falha de checagem com a mensagem original', async () => {
    const entry = await checkSkillUpdate(
      skill({ source: { kind: 'npm', location: 'pacote' } }),
      deps({
        npmVersion: async () => {
          throw new Error('Registro npm respondeu 503 para "pacote".');
        },
      }),
    );
    expect(entry.status).toBe('check_failed');
    expect(entry.detail).toContain('503');
  });
});

describe('origem git', () => {
  it('sem commit registrado, a verificação é impossível e diz como habilitá-la', async () => {
    const d = deps();
    const entry = await checkSkillUpdate(
      skill({ source: { kind: 'git', location: 'https://exemplo.test/repo.git' } }),
      d,
    );
    expect(entry.status).toBe('check_failed');
    expect(entry.detail).toContain('atualize uma vez');
    expect(d.remoteCommit).not.toHaveBeenCalled();
  });

  it('mesmo commit no remoto fica em dia', async () => {
    const sha = 'a'.repeat(40);
    const entry = await checkSkillUpdate(
      skill({ source: { kind: 'git', location: 'https://exemplo.test/repo.git', commit: sha } }),
      deps({ remoteCommit: async () => sha }),
    );
    expect(entry.status).toBe('up_to_date');
  });

  it('commit novo no remoto vira atualização disponível, rotulada pelo sha curto', async () => {
    const entry = await checkSkillUpdate(
      skill({ source: { kind: 'git', location: 'https://exemplo.test/repo.git#skills/x', commit: 'a'.repeat(40) } }),
      deps({ remoteCommit: async () => 'b'.repeat(40) }),
    );
    expect(entry.status).toBe('update_available');
    expect(entry.available_version).toBe('bbbbbbb');
    expect(entry.detail).toContain('aaaaaaa');
  });
});

describe('sem origem', () => {
  it('skill instalada antes da gravação de origem não é erro, é "sem origem"', async () => {
    const entry = await checkSkillUpdate(skill({ source: undefined }), deps());
    expect(entry.status).toBe('no_source');
    expect(entry.detail).toContain('Informe a origem');
  });
});

describe('runtime Pi', () => {
  const info = (patch: Partial<PiRuntimeUpdateInfo> = {}): PiRuntimeUpdateInfo => ({
    activeVersion: '0.80.10',
    activeSource: 'embedded',
    bundledVersion: '0.80.10',
    managedVersion: null,
    previousVersion: null,
    latestVersion: '0.80.10',
    checkError: null,
    ...patch,
  });

  it('versão publicada diferente da ativa vira atualização disponível', () => {
    expect(piEntry(info({ latestVersion: '0.81.0' })).status).toBe('update_available');
  });

  it('mesma versão fica em dia', () => {
    expect(piEntry(info()).status).toBe('up_to_date');
  });

  it('erro de consulta vira falha de checagem com o motivo', () => {
    const entry = piEntry(info({ latestVersion: null, checkError: 'registro npm inacessível' }));
    expect(entry.status).toBe('check_failed');
    expect(entry.detail).toBe('registro npm inacessível');
  });

  it('runtime não resolvido é falha de checagem, não "em dia"', () => {
    expect(piEntry(info({ activeVersion: null })).status).toBe('check_failed');
  });
});

describe('relatório', () => {
  const piOk = async (): Promise<PiRuntimeUpdateInfo> => ({
    activeVersion: '0.80.10',
    activeSource: 'embedded',
    bundledVersion: '0.80.10',
    managedVersion: null,
    previousVersion: null,
    latestVersion: '0.81.0',
    checkError: null,
  });

  it('o Pi vem primeiro e as skills mantêm a ordem recebida', async () => {
    const src = tempDir();
    const report = await buildUpdatesReport(
      [
        skill({ skill_package_id: 'sk_a', name: 'a', source: { kind: 'folder', location: src } }),
        skill({ skill_package_id: 'sk_b', name: 'b', source: { kind: 'folder', location: src } }),
      ],
      piOk,
      deps(),
    );
    expect(report.entries.map((e) => e.id)).toEqual(['pi', 'sk_a', 'sk_b']);
    expect(report.checked_at).toBe('2026-08-08T12:00:00.000Z');
  });

  it('um item falhando não derruba o relatório', async () => {
    const src = tempDir();
    const report = await buildUpdatesReport(
      [
        skill({ skill_package_id: 'sk_quebrada', source: { kind: 'npm', location: 'pacote' } }),
        skill({ skill_package_id: 'sk_ok', source: { kind: 'folder', location: src } }),
      ],
      piOk,
      deps({
        npmVersion: async () => {
          throw new Error('rede fora');
        },
      }),
    );
    expect(report.entries.map((e) => e.status)).toEqual(['update_available', 'check_failed', 'up_to_date']);
  });

  it('falha ao consultar o runtime Pi não derruba as skills', async () => {
    const src = tempDir();
    const report = await buildUpdatesReport(
      [skill({ source: { kind: 'folder', location: src } })],
      async () => {
        throw new Error('pi indisponível');
      },
      deps(),
    );
    expect(report.entries[0]).toMatchObject({ id: 'pi', status: 'check_failed', detail: 'pi indisponível' });
    expect(report.entries[1]?.status).toBe('up_to_date');
  });
});
