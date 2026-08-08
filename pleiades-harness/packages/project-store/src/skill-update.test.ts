/**
 * Atualização de skill instalada (reinstalação por cima).
 *
 * Exercita a pilha real: `JsonStore` materializando de uma pasta de origem para o dir
 * gerenciado do Pi embarcado. Como no e2e da F9, o único ponto simulado é `$HOME` — o
 * `~/.pleiades` do usuário nunca é tocado.
 */
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { JsonStore } from './json-store';

const roots: string[] = [];
const ORIGINAL_HOME = process.env.HOME;

function tempDir(prefix = 'pleiades-skill-update-'): string {
  const dir = mkdtempSync(join(tmpdir(), prefix));
  roots.push(dir);
  return dir;
}

/** Pasta de origem com um SKILL.md de versão controlada. */
function sourceSkill(dir: string, version: string, extra: Record<string, string> = {}): string {
  mkdirSync(dir, { recursive: true });
  writeFileSync(
    join(dir, 'SKILL.md'),
    `---\nname: exemplo\ndescription: Skill de teste\nversion: ${version}\n---\n\nCorpo v${version}.\n`,
    'utf8',
  );
  for (const [rel, content] of Object.entries(extra)) {
    mkdirSync(join(dir, rel, '..'), { recursive: true });
    writeFileSync(join(dir, rel), content, 'utf8');
  }
  return dir;
}

function newStore(home: string): JsonStore {
  process.env.HOME = home;
  const store = new JsonStore();
  process.env.HOME = ORIGINAL_HOME;
  return store;
}

let home: string;
let store: JsonStore;
let skillsDir: string;

beforeEach(() => {
  home = tempDir('pleiades-home-');
  store = newStore(home);
  // F19 §7.2 — skills passaram a ser instaladas por Workspace; sem Workspace escolhido,
  // o alvo é o `Default`.
  skillsDir = join(home, '.pleiades', 'workspaces', 'default', 'skills');
});

afterEach(() => {
  process.env.HOME = ORIGINAL_HOME;
  for (const dir of roots.splice(0)) rmSync(dir, { recursive: true, force: true });
});

/**
 * `agentsSkillsDir()` resolve `~/.agents/skills` a cada chamada, então a importação
 * precisa rodar com o HOME temporário — senão leria o diretório real da máquina.
 */
function withTempHome<T>(fn: () => T): T {
  process.env.HOME = home;
  try {
    return fn();
  } finally {
    process.env.HOME = ORIGINAL_HOME;
  }
}

describe('importSkill (skills globais da máquina)', () => {
  it('grava a pasta de origem, então atualizar depois é um clique', () => {
    const global = join(home, '.agents', 'skills', 'graphify');
    sourceSkill(global, '1.0.0');

    withTempHome(() => store.importSkill('graphify'));

    const imported = store.listSkillPackages().find((s) => s.skill_package_id === 'sk_graphify');
    expect(imported?.source).toEqual({ kind: 'folder', location: global });

    // O instalador da skill grava a versão nova no mesmo lugar; o botão reimporta dali.
    sourceSkill(global, '2.0.0');
    const { pkg, changed } = store.updateSkillPackage('sk_graphify');

    expect(changed).toBe(true);
    expect(pkg.version).toBe('2.0.0');
    expect(readFileSync(join(skillsDir, 'graphify', 'SKILL.md'), 'utf8')).toContain('Corpo v2.0.0');
  });
});

describe('updateSkillPackage', () => {
  it('grava a origem na instalação e reinstala por cima sem pedir nada', () => {
    const src = sourceSkill(join(tempDir(), 'exemplo'), '1.0.0');
    const installed = store.installSkillPackage({ kind: 'folder', location: src });
    expect(installed.version).toBe('1.0.0');
    expect(installed.source).toEqual({ kind: 'folder', location: src });

    sourceSkill(src, '2.0.0');
    const { pkg, changed } = store.updateSkillPackage(installed.skill_package_id);

    expect(changed).toBe(true);
    expect(pkg.version).toBe('2.0.0');
    expect(readFileSync(join(skillsDir, 'exemplo', 'SKILL.md'), 'utf8')).toContain('Corpo v2.0.0');
  });

  it('mantém a pasta, o id e o estado habilitado/desabilitado', () => {
    const src = sourceSkill(join(tempDir(), 'exemplo'), '1.0.0');
    const installed = store.installSkillPackage({ kind: 'folder', location: src });
    store.setSkillPackageEnabled(installed.skill_package_id, false);

    sourceSkill(src, '1.1.0');
    const { pkg } = store.updateSkillPackage(installed.skill_package_id);

    // O id vem da pasta e é referenciado por personas e conversas: não pode mudar.
    expect(pkg.skill_package_id).toBe(installed.skill_package_id);
    expect(pkg.install_path).toBe(installed.install_path);
    expect(pkg.enabled).toBe(false);
    expect(pkg.installed_at).toBe(installed.installed_at);
    expect(new Date(pkg.updated_at).getTime()).toBeGreaterThanOrEqual(
      new Date(installed.installed_at).getTime(),
    );
  });

  it('reporta changed=false quando o conteúdo é idêntico', () => {
    const src = sourceSkill(join(tempDir(), 'exemplo'), '1.0.0');
    const installed = store.installSkillPackage({ kind: 'folder', location: src });

    expect(store.updateSkillPackage(installed.skill_package_id).changed).toBe(false);
  });

  it('substitui o conteúdo em vez de mesclar (arquivo removido na origem some)', () => {
    const src = sourceSkill(join(tempDir(), 'exemplo'), '1.0.0', { 'reference/antigo.md': 'sai' });
    const installed = store.installSkillPackage({ kind: 'folder', location: src });
    expect(existsSync(join(skillsDir, 'exemplo', 'reference', 'antigo.md'))).toBe(true);

    rmSync(join(src, 'reference'), { recursive: true, force: true });
    store.updateSkillPackage(installed.skill_package_id);

    expect(existsSync(join(skillsDir, 'exemplo', 'reference', 'antigo.md'))).toBe(false);
  });

  it('exige origem quando a instalação não tem uma registrada', () => {
    // Simula o legado: pasta na mão no dir gerenciado, sem passar pelo installer.
    sourceSkill(join(skillsDir, 'legada'), '3.8.0');
    const legada = store.listSkillPackages().find((s) => s.skill_package_id === 'sk_legada');
    expect(legada?.source).toBeUndefined();

    expect(() => store.updateSkillPackage('sk_legada')).toThrow(/origem/i);

    const src = sourceSkill(join(tempDir(), 'legada'), '4.0.4');
    const { pkg } = store.updateSkillPackage('sk_legada', { kind: 'folder', location: src });
    expect(pkg.version).toBe('4.0.4');
    // A origem informada uma vez fica gravada para o próximo clique.
    expect(store.listSkillPackages().find((s) => s.skill_package_id === 'sk_legada')?.source).toEqual({
      kind: 'folder',
      location: src,
    });
  });

  it('deixa a instalação atual intacta quando a origem falha', () => {
    const src = sourceSkill(join(tempDir(), 'exemplo'), '1.0.0');
    const installed = store.installSkillPackage({ kind: 'folder', location: src });

    expect(() =>
      store.updateSkillPackage(installed.skill_package_id, { kind: 'folder', location: '/nao/existe' }),
    ).toThrow();

    const after = store.listSkillPackages().find((s) => s.skill_package_id === installed.skill_package_id);
    expect(after?.version).toBe('1.0.0');
    expect(readFileSync(join(skillsDir, 'exemplo', 'SKILL.md'), 'utf8')).toContain('Corpo v1.0.0');
  });

  it('deixa a instalação atual intacta quando a validação (F8) rejeita a origem nova', () => {
    const src = sourceSkill(join(tempDir(), 'exemplo'), '1.0.0');
    const installed = store.installSkillPackage({ kind: 'folder', location: src });

    sourceSkill(src, '2.0.0');
    expect(() =>
      store.updateSkillPackage(installed.skill_package_id, undefined, () => {
        throw new Error('rejeitado pelo scanner');
      }),
    ).toThrow(/rejeitado pelo scanner/);

    expect(readFileSync(join(skillsDir, 'exemplo', 'SKILL.md'), 'utf8')).toContain('Corpo v1.0.0');
  });

  it('recusa origem sem manifesto de skill', () => {
    const src = sourceSkill(join(tempDir(), 'exemplo'), '1.0.0');
    const installed = store.installSkillPackage({ kind: 'folder', location: src });

    const vazia = tempDir('pleiades-sem-manifesto-');
    writeFileSync(join(vazia, 'README.md'), 'sem SKILL.md', 'utf8');

    expect(() =>
      store.updateSkillPackage(installed.skill_package_id, { kind: 'folder', location: vazia }),
    ).toThrow(/SKILL\.md/);
    expect(readFileSync(join(skillsDir, 'exemplo', 'SKILL.md'), 'utf8')).toContain('Corpo v1.0.0');
  });

  it('não lista pastas internas da atualização como skills', () => {
    mkdirSync(join(skillsDir, '.staging-abc'), { recursive: true });
    sourceSkill(join(skillsDir, 'valida'), '1.0.0');

    expect(store.listSkillPackages().map((s) => s.skill_package_id)).toEqual(['sk_valida']);
  });
});
