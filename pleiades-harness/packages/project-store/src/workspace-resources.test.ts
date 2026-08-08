/**
 * F19 Fase 1c — skills e ferramentas por Workspace (§7, critérios do §12.3).
 *
 * É o objetivo que motivou a feature: isolar conjuntos de capacidades por tipo de trabalho.
 * A instalação é FÍSICA por Workspace (§7.1) — o diretório é o que define a que ambiente uma
 * skill pertence —, e é isso que torna divergência de versão livre em vez de exigir o
 * registry versionado que a arquitetura original pedia.
 *
 * Como no e2e da F9, o único ponto simulado é `$HOME`: o `~/.pleiades` real nunca é tocado.
 */
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { WORKSPACE_DEFAULT_ID } from '@pleiades/contracts';
import { JsonStore, embeddedPiSkillsDir, isManagedResourcePath, legacyPiSkillsDir } from './json-store';

const roots: string[] = [];
const ORIGINAL_HOME = process.env.HOME;

function tempDir(prefix: string): string {
  const dir = mkdtempSync(join(tmpdir(), prefix));
  roots.push(dir);
  return dir;
}

/** Pasta de origem de uma skill, com versão controlada. */
function sourceSkill(name: string, version: string): string {
  const dir = join(tempDir('pleiades-src-'), name);
  mkdirSync(dir, { recursive: true });
  writeFileSync(
    join(dir, 'SKILL.md'),
    `---\nname: ${name}\ndescription: Skill de teste\nversion: ${version}\n---\n\nCorpo v${version}.\n`,
    'utf8',
  );
  return dir;
}

let home: string;
let dataDir: string;

/** O store resolve `$HOME` na construção; fora dela, o `$HOME` real volta (ver `dataRoot`). */
function newStore(): JsonStore {
  process.env.HOME = home;
  const store = new JsonStore();
  process.env.HOME = ORIGINAL_HOME;
  return store;
}

beforeEach(() => {
  home = tempDir('pleiades-home-');
  dataDir = join(home, '.pleiades');
});

afterEach(() => {
  process.env.HOME = ORIGINAL_HOME;
  for (const dir of roots.splice(0)) rmSync(dir, { recursive: true, force: true });
});

const skillsOf = (workspaceId: string): string => join(dataDir, 'workspaces', workspaceId, 'skills');

describe('F19 §7 — skills e ferramentas por Workspace', () => {
  /* ── §12.3.1/2 — a instalação pertence ao ambiente ────────────────────────── */

  it('instala só no Workspace ativo e não vaza para o outro', () => {
    const store = newStore();
    const b = store.createWorkspace({ name: 'Bravo' });

    store.installSkillPackage({ kind: 'folder', location: sourceSkill('alfa-only', '1.0.0') });
    expect(store.listSkillPackages().map((p) => p.name)).toContain('alfa-only');

    store.setActiveWorkspace(b.workspace_id);
    expect(store.listSkillPackages().map((p) => p.name)).not.toContain('alfa-only');

    // E o isolamento é físico: a pasta existe num, não no outro.
    expect(existsSync(join(skillsOf(WORKSPACE_DEFAULT_ID), 'alfa-only'))).toBe(true);
    expect(existsSync(join(skillsOf(b.workspace_id), 'alfa-only'))).toBe(false);
  });

  it('permite o mesmo nome em Workspaces diferentes, em versões diferentes', () => {
    // O cenário declarado pelo usuário: a mesma capacidade numa versão antiga num ambiente e
    // numa nova em outro, por falta de atualização — e isso não é problema.
    const store = newStore();
    const b = store.createWorkspace({ name: 'Bravo' });

    store.installSkillPackage({ kind: 'folder', location: sourceSkill('impeccable', '1.2.0') });
    store.setActiveWorkspace(b.workspace_id);
    store.installSkillPackage({ kind: 'folder', location: sourceSkill('impeccable', '1.5.0') });

    expect(store.listSkillPackages().find((p) => p.name === 'impeccable')?.version).toBe('1.5.0');
    store.setActiveWorkspace(WORKSPACE_DEFAULT_ID);
    expect(store.listSkillPackages().find((p) => p.name === 'impeccable')?.version).toBe('1.2.0');
  });

  it('não compartilha estado de habilitação entre cópias homônimas', () => {
    // Os ids derivam do nome da pasta e são iguais nos dois ambientes (§7.4). Num mapa plano
    // de overrides, desabilitar num desabilitaria no outro.
    const store = newStore();
    const b = store.createWorkspace({ name: 'Bravo' });
    store.installSkillPackage({ kind: 'folder', location: sourceSkill('impeccable', '1.2.0') });
    store.setActiveWorkspace(b.workspace_id);
    store.installSkillPackage({ kind: 'folder', location: sourceSkill('impeccable', '1.5.0') });

    const id = store.listSkillPackages().find((p) => p.name === 'impeccable')!.skill_package_id;
    store.setSkillPackageEnabled(id, false);
    expect(store.listSkillPackages().find((p) => p.name === 'impeccable')!.enabled).toBe(false);

    store.setActiveWorkspace(WORKSPACE_DEFAULT_ID);
    expect(store.listSkillPackages().find((p) => p.name === 'impeccable')!.enabled).toBe(true);
  });

  it('atualizar num Workspace não mexe no outro', () => {
    const store = newStore();
    const b = store.createWorkspace({ name: 'Bravo' });
    store.installSkillPackage({ kind: 'folder', location: sourceSkill('impeccable', '1.2.0') });
    const id = store.listSkillPackages()[0]!.skill_package_id;
    store.copySkillPackageToWorkspace(id, b.workspace_id);

    store.updateSkillPackage(id, { kind: 'folder', location: sourceSkill('impeccable', '2.0.0') });

    expect(store.listSkillPackages().find((p) => p.name === 'impeccable')!.version).toBe('2.0.0');
    store.setActiveWorkspace(b.workspace_id);
    expect(store.listSkillPackages().find((p) => p.name === 'impeccable')!.version).toBe('1.2.0');
  });

  it('desinstalar num Workspace não afeta a cópia no outro', () => {
    const store = newStore();
    const b = store.createWorkspace({ name: 'Bravo' });
    store.installSkillPackage({ kind: 'folder', location: sourceSkill('compartilhada', '1.0.0') });
    const id = store.listSkillPackages()[0]!.skill_package_id;
    store.copySkillPackageToWorkspace(id, b.workspace_id);

    store.removeSkillPackage(id);

    expect(store.listSkillPackages()).toHaveLength(0);
    store.setActiveWorkspace(b.workspace_id);
    expect(store.listSkillPackages().map((p) => p.name)).toEqual(['compartilhada']);
  });

  /* ── §7.5 — copiar entre Workspaces ───────────────────────────────────────── */

  it('copia a skill para outro Workspace preservando conteúdo e habilitação', () => {
    const store = newStore();
    const b = store.createWorkspace({ name: 'Bravo' });
    store.installSkillPackage({ kind: 'folder', location: sourceSkill('portatil', '1.0.0') });
    const id = store.listSkillPackages()[0]!.skill_package_id;
    store.setSkillPackageEnabled(id, false);

    store.copySkillPackageToWorkspace(id, b.workspace_id);
    store.setActiveWorkspace(b.workspace_id);

    const copied = store.listSkillPackages().find((p) => p.name === 'portatil')!;
    expect(copied.version).toBe('1.0.0');
    // Chegar habilitada obrigaria o usuário a reconfigurar o que acabou de copiar.
    expect(copied.enabled).toBe(false);
    expect(readFileSync(join(skillsOf(b.workspace_id), 'portatil', 'SKILL.md'), 'utf8')).toContain('v1.0.0');
  });

  it('recusa copiar por cima e recusa destino inválido', () => {
    const store = newStore();
    const b = store.createWorkspace({ name: 'Bravo' });
    store.installSkillPackage({ kind: 'folder', location: sourceSkill('unica', '1.0.0') });
    const id = store.listSkillPackages()[0]!.skill_package_id;
    store.copySkillPackageToWorkspace(id, b.workspace_id);

    // Sobrescrever silenciosamente esconderia a divergência de versão — que é o que o
    // usuário precisa ver para decidir.
    expect(() => store.copySkillPackageToWorkspace(id, b.workspace_id)).toThrow(/Já existe/i);
    expect(() => store.copySkillPackageToWorkspace(id, 'nao-existe')).toThrow(/destino não encontrado/i);
    expect(() => store.copySkillPackageToWorkspace(id, WORKSPACE_DEFAULT_ID)).toThrow(/já está neste workspace/i);
  });

  it('informa em quais Workspaces a capacidade existe, e em que versão', () => {
    const store = newStore();
    const b = store.createWorkspace({ name: 'Bravo' });
    store.installSkillPackage({ kind: 'folder', location: sourceSkill('impeccable', '1.2.0') });
    const id = store.listSkillPackages()[0]!.skill_package_id;
    store.setActiveWorkspace(b.workspace_id);
    store.installSkillPackage({ kind: 'folder', location: sourceSkill('impeccable', '1.5.0') });

    const presence = store.listPackagePresence(id, 'skill');
    expect(presence).toHaveLength(2);
    expect(presence.find((p) => p.workspace_id === WORKSPACE_DEFAULT_ID)?.version).toBe('1.2.0');
    expect(presence.find((p) => p.workspace_id === b.workspace_id)?.version).toBe('1.5.0');
  });

  /* ── §7.6 — migração das raízes globais ───────────────────────────────────── */

  it('move para o Default o que estava na raiz global antiga', () => {
    // Instalação anterior à F19: skills na raiz compartilhada do Pi.
    const legacy = legacyPiSkillsDir(dataDir);
    mkdirSync(join(legacy, 'antiga'), { recursive: true });
    writeFileSync(
      join(legacy, 'antiga', 'SKILL.md'),
      '---\nname: antiga\ndescription: De antes\nversion: 0.9.0\n---\n\nCorpo.\n',
      'utf8',
    );

    const store = newStore();

    expect(store.listSkillPackages().map((p) => p.name)).toEqual(['antiga']);
    expect(existsSync(join(skillsOf(WORKSPACE_DEFAULT_ID), 'antiga'))).toBe(true);
    // Mover, e não copiar: uma árvore órfã continuaria sendo achada pela descoberta
    // automática do Pi, que é o vazamento que o §7.3 fecha.
    expect(existsSync(join(legacy, 'antiga'))).toBe(false);
  });

  it('é idempotente e registra a movimentação na auditoria', () => {
    const legacy = legacyPiSkillsDir(dataDir);
    mkdirSync(join(legacy, 'antiga'), { recursive: true });
    writeFileSync(join(legacy, 'antiga', 'SKILL.md'), '---\nname: antiga\nversion: 0.9.0\n---\n', 'utf8');

    const first = newStore();
    expect(first.listAuditEvents().some((e) => e.kind === 'workspace.resources.migrate')).toBe(true);

    const second = newStore();
    expect(second.listSkillPackages().map((p) => p.name)).toEqual(['antiga']);
    expect(second.listAuditEvents().filter((e) => e.kind === 'workspace.resources.migrate')).toHaveLength(1);
  });

  it('não sobrescreve o que já existe no destino', () => {
    const store = newStore();
    store.installSkillPackage({ kind: 'folder', location: sourceSkill('disputada', '2.0.0') });

    // Um resto da raiz antiga, com o mesmo nome e conteúdo diferente.
    const legacy = legacyPiSkillsDir(dataDir);
    mkdirSync(join(legacy, 'disputada'), { recursive: true });
    writeFileSync(join(legacy, 'disputada', 'SKILL.md'), '---\nname: disputada\nversion: 0.1.0\n---\n', 'utf8');

    expect(newStore().listSkillPackages().find((p) => p.name === 'disputada')!.version).toBe('2.0.0');
  });

  /* ── §7.2 — o gate de "abrir pasta" acompanha a partição ──────────────────── */

  it('reconhece como gerenciado o caminho de qualquer Workspace, e recusa o resto', () => {
    process.env.HOME = home;
    try {
      const wsSkill = join(embeddedPiSkillsDir('cyber'), 'alguma');
      expect(isManagedResourcePath(wsSkill)).toBe(true);
      expect(isManagedResourcePath(join(legacyPiSkillsDir(), 'antiga'))).toBe(true);

      // A raiz do Workspace e a própria pasta `skills/` não são pacote: liberar o gate ali
      // deixaria abrir a árvore inteira do ambiente.
      expect(isManagedResourcePath(embeddedPiSkillsDir('cyber'))).toBe(false);
      expect(isManagedResourcePath(join(dataDir, 'workspaces', 'cyber'))).toBe(false);
      expect(isManagedResourcePath(join(home, 'outro-lugar'))).toBe(false);
    } finally {
      process.env.HOME = ORIGINAL_HOME;
    }
  });

  /* ── §12.3.9 — a raiz antiga não pode ressuscitar ─────────────────────────── */

  it('deixa de manter a raiz global depois de migrar', () => {
    const legacy = legacyPiSkillsDir(dataDir);
    mkdirSync(join(legacy, 'antiga'), { recursive: true });
    writeFileSync(join(legacy, 'antiga', 'SKILL.md'), '---\nname: antiga\nversion: 0.9.0\n---\n', 'utf8');
    newStore();

    // Se ela voltar a existir, a descoberta automática do Pi pode reintroduzir o vazamento.
    expect(existsSync(legacy)).toBe(false);
  });
});
