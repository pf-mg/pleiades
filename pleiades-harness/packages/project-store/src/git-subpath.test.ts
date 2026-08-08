/**
 * Origem Git com subpasta (`url#caminho/dentro/do/repo`).
 *
 * Existe porque o formato dominante hoje é o repositório que hospeda várias skills em
 * `.pi/skills/<nome>` ou `skills/<nome>`: clonar a raiz instalaria um pacote sem SKILL.md
 * no topo, que a listagem leria pelo package.json de outro artefato.
 *
 * O clone é de um repositório **local** criado no tmp — nenhum teste vai à rede.
 */
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { JsonStore, parseGitLocation } from './json-store';

const roots: string[] = [];
const ORIGINAL_HOME = process.env.HOME;

function tempDir(prefix = 'pleiades-git-'): string {
  const dir = mkdtempSync(join(tmpdir(), prefix));
  roots.push(dir);
  return dir;
}

/** Repositório com o mesmo formato do impeccable: skill em `.pi/skills/<nome>`. */
function repoWithSkillInSubdir(version: string): string {
  const repo = tempDir('pleiades-repo-');
  const skill = join(repo, '.pi', 'skills', 'exemplo');
  mkdirSync(skill, { recursive: true });
  writeFileSync(
    join(skill, 'SKILL.md'),
    `---\nname: exemplo\ndescription: Skill em subpasta\nversion: ${version}\n---\n\nCorpo v${version}.\n`,
    'utf8',
  );
  mkdirSync(join(skill, 'reference'), { recursive: true });
  writeFileSync(join(skill, 'reference', 'guia.md'), 'guia', 'utf8');
  // Ruído da raiz que NÃO pode acabar dentro do pacote instalado.
  writeFileSync(join(repo, 'package.json'), JSON.stringify({ name: 'cli', version: '0.1.0' }), 'utf8');
  mkdirSync(join(repo, 'demos'), { recursive: true });
  writeFileSync(join(repo, 'demos', 'pesado.txt'), 'x'.repeat(1000), 'utf8');

  const git = (...args: string[]): void => {
    execFileSync('git', ['-C', repo, ...args], { stdio: 'pipe' });
  };
  git('init', '-q');
  git('add', '-A');
  execFileSync(
    'git',
    ['-C', repo, '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '-m', 'skill'],
    { stdio: 'pipe' },
  );
  return repo;
}

let home: string;
let store: JsonStore;
let skillsDir: string;

beforeEach(() => {
  home = tempDir('pleiades-home-');
  process.env.HOME = home;
  store = new JsonStore();
  process.env.HOME = ORIGINAL_HOME;
  // F19 §7.2 — skills passaram a ser instaladas por Workspace; sem Workspace escolhido,
  // o alvo é o `Default`.
  skillsDir = join(home, '.pleiades', 'workspaces', 'default', 'skills');
});

afterEach(() => {
  process.env.HOME = ORIGINAL_HOME;
  for (const dir of roots.splice(0)) rmSync(dir, { recursive: true, force: true });
});

describe('parseGitLocation', () => {
  it('sem "#" trata tudo como URL', () => {
    expect(parseGitLocation('https://h/o/r.git')).toEqual({ url: 'https://h/o/r.git', subpath: null, ref: null });
  });

  it('separa a subpasta e normaliza barras nas pontas', () => {
    expect(parseGitLocation('https://h/o/r.git#/.pi/skills/x/')).toEqual({
      url: 'https://h/o/r.git',
      subpath: '.pi/skills/x',
      ref: null,
    });
  });

  it('"#" vazio equivale a repositório inteiro', () => {
    expect(parseGitLocation('https://h/o/r.git#').subpath).toBeNull();
  });

  it('barra inicial é lida como raiz do repositório, não do sistema de arquivos', () => {
    expect(parseGitLocation('https://h/o/r.git#/etc/passwd').subpath).toBe('etc/passwd');
  });

  it('recusa ".." (leitura fora do clone)', () => {
    expect(() => parseGitLocation('https://h/o/r.git#../../etc')).toThrow(/relativo/i);
    expect(() => parseGitLocation('https://h/o/r.git#skills/../../fora')).toThrow(/relativo/i);
  });

  it('exige URL antes do "#"', () => {
    expect(() => parseGitLocation('#skills/x')).toThrow(/URL/i);
  });
});

describe('parseGitLocation — URL de navegação do GitHub/GitLab', () => {
  it('entende a URL da pasta copiada do navegador', () => {
    expect(parseGitLocation('https://github.com/mvanhorn/last30days-skill/tree/main/skills/last30days')).toEqual({
      url: 'https://github.com/mvanhorn/last30days-skill.git',
      subpath: 'skills/last30days',
      ref: 'main',
    });
  });

  it('carrega o branch/tag da URL', () => {
    expect(parseGitLocation('https://github.com/o/r/tree/v2.1.0/skills/x').ref).toBe('v2.1.0');
  });

  it('entende o formato do GitLab (/-/tree/)', () => {
    expect(parseGitLocation('https://gitlab.com/o/r/-/tree/main/skills/x')).toEqual({
      url: 'https://gitlab.com/o/r.git',
      subpath: 'skills/x',
      ref: 'main',
    });
  });

  it('URL de branch sem pasta clona o repositório inteiro naquele ref', () => {
    expect(parseGitLocation('https://github.com/o/r/tree/main')).toEqual({
      url: 'https://github.com/o/r.git',
      subpath: null,
      ref: 'main',
    });
  });

  it('recusa URL de arquivo com uma mensagem acionável', () => {
    expect(() => parseGitLocation('https://github.com/o/r/blob/main/skills/x/SKILL.md')).toThrow(/arquivo/i);
  });

  it('ignora query string (…?plain=1)', () => {
    expect(parseGitLocation('https://github.com/o/r/tree/main/skills/x?plain=1').subpath).toBe('skills/x');
  });

  it('não mexe na URL de clone comum', () => {
    expect(parseGitLocation('https://github.com/o/r.git')).toEqual({
      url: 'https://github.com/o/r.git',
      subpath: null,
      ref: null,
    });
  });

  it('a forma explícita com "#" tem precedência', () => {
    expect(parseGitLocation('https://github.com/o/r.git#skills/x')).toEqual({
      url: 'https://github.com/o/r.git',
      subpath: 'skills/x',
      ref: null,
    });
  });
});

describe('instalação por Git com subpasta', () => {
  it('instala só a subpasta, com o nome dela e o SKILL.md no topo', () => {
    const repo = repoWithSkillInSubdir('4.0.4');

    const pkg = store.installSkillPackage({ kind: 'git', location: `${repo}#.pi/skills/exemplo` });

    expect(pkg.skill_package_id).toBe('sk_exemplo');
    expect(pkg.version).toBe('4.0.4');
    expect(existsSync(join(skillsDir, 'exemplo', 'SKILL.md'))).toBe(true);
    expect(existsSync(join(skillsDir, 'exemplo', 'reference', 'guia.md'))).toBe(true);
    // Nada da raiz do repositório entra no pacote.
    expect(existsSync(join(skillsDir, 'exemplo', 'demos'))).toBe(false);
    expect(existsSync(join(skillsDir, 'exemplo', 'package.json'))).toBe(false);
    expect(existsSync(join(skillsDir, 'exemplo', '.git'))).toBe(false);
  });

  it('a origem gravada inclui a subpasta, então atualizar é um clique', () => {
    const repo = repoWithSkillInSubdir('4.0.4');
    const location = `${repo}#.pi/skills/exemplo`;
    const pkg = store.installSkillPackage({ kind: 'git', location });
    expect(pkg.source).toMatchObject({ kind: 'git', location });

    // Nova versão publicada no repositório.
    const skill = join(repo, '.pi', 'skills', 'exemplo');
    writeFileSync(
      join(skill, 'SKILL.md'),
      '---\nname: exemplo\ndescription: Skill em subpasta\nversion: 4.1.0\n---\n\nCorpo v4.1.0.\n',
      'utf8',
    );
    execFileSync('git', ['-C', repo, 'add', '-A'], { stdio: 'pipe' });
    execFileSync(
      'git',
      ['-C', repo, '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '-m', 'v4.1.0'],
      { stdio: 'pipe' },
    );

    const { pkg: updated, changed } = store.updateSkillPackage('sk_exemplo');

    expect(changed).toBe(true);
    expect(updated.version).toBe('4.1.0');
    expect(readFileSync(join(skillsDir, 'exemplo', 'SKILL.md'), 'utf8')).toContain('Corpo v4.1.0');
  });

  /**
   * F18 §5 — sem o commit gravado, verificar novidade num repositório exigiria cloná-lo.
   * O commit precisa acompanhar a instalação: o da instalação é o HEAD do momento, e o da
   * atualização é o HEAD novo — senão a verificação seguinte compararia contra o passado.
   */
  it('grava o commit materializado, e o atualiza junto com o conteúdo', () => {
    const repo = repoWithSkillInSubdir('4.0.4');
    const location = `${repo}#.pi/skills/exemplo`;
    const head = (): string =>
      execFileSync('git', ['-C', repo, 'rev-parse', 'HEAD'], { stdio: 'pipe' }).toString().trim();

    const primeiro = head();
    const pkg = store.installSkillPackage({ kind: 'git', location });
    expect(pkg.source?.commit).toBe(primeiro);

    const skill = join(repo, '.pi', 'skills', 'exemplo');
    writeFileSync(
      join(skill, 'SKILL.md'),
      '---\nname: exemplo\ndescription: Skill em subpasta\nversion: 4.1.0\n---\n\nCorpo v4.1.0.\n',
      'utf8',
    );
    execFileSync('git', ['-C', repo, 'add', '-A'], { stdio: 'pipe' });
    execFileSync(
      'git',
      ['-C', repo, '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-q', '-m', 'v4.1.0'],
      { stdio: 'pipe' },
    );
    const segundo = head();
    expect(segundo).not.toBe(primeiro);

    const { pkg: updated } = store.updateSkillPackage('sk_exemplo');
    expect(updated.source?.commit).toBe(segundo);
  });

  it('atualizar de uma origem de pasta apaga o commit da origem Git anterior', () => {
    const repo = repoWithSkillInSubdir('4.0.4');
    store.installSkillPackage({ kind: 'git', location: `${repo}#.pi/skills/exemplo` });

    // Trocar de origem tem de limpar o commit: mantê-lo faria a verificação seguinte
    // comparar uma pasta local contra o sha de um repositório que não é mais a origem.
    const pasta = join(repo, '.pi', 'skills', 'exemplo');
    const { pkg } = store.updateSkillPackage('sk_exemplo', { kind: 'folder', location: pasta });

    expect(pkg.source).toEqual({ kind: 'folder', location: pasta });
    expect(pkg.source?.commit).toBeUndefined();
  });

  it('subpasta inexistente falha sem deixar pacote pela metade', () => {
    const repo = repoWithSkillInSubdir('4.0.4');

    expect(() => store.installSkillPackage({ kind: 'git', location: `${repo}#skills/nao-existe` })).toThrow(
      /não existe no repositório/,
    );
    expect(store.listSkillPackages()).toEqual([]);
    expect(existsSync(join(skillsDir, 'nao-existe'))).toBe(false);
  });

  it('sem subpasta continua clonando o repositório inteiro (comportamento anterior)', () => {
    const repo = repoWithSkillInSubdir('4.0.4');
    const name = repo.split('/').pop()!;

    store.installSkillPackage({ kind: 'git', location: repo });

    expect(existsSync(join(skillsDir, name, 'demos', 'pesado.txt'))).toBe(true);
    expect(existsSync(join(skillsDir, name, '.git'))).toBe(false);
  });
});
