/**
 * Mudar a pasta de um projeto.
 *
 * O que se quer provar é o que dói se estiver errado: (1) a vistoria recusa o que precisa
 * recusar ANTES de tocar em byte nenhum; (2) o conteúdo chega inteiro do outro lado,
 * incluindo os ocultos que são o caso (`.git`, `.pleiades`, `.AGENTS.md`); (3) uma falha no
 * meio devolve tudo para a origem; (4) o registro passa a apontar para a pasta nova sem que
 * as conversas se mexam.
 *
 * A rota de cópia (volumes diferentes) não é exercitada aqui: um segundo volume não se cria
 * dentro de um teste. Ela é o caminho que só apaga a origem depois de conferir o destino.
 */
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import os, { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { JsonStore } from './json-store';
import { applyProjectMoveToStore, inspectProjectMove, moveProjectTree } from './project-move';

const temps: string[] = [];
const ORIGINAL_DATA_DIR = process.env.PLEIADES_DATA_DIR;

function tempDir(prefix: string): string {
  const dir = mkdtempSync(join(tmpdir(), prefix));
  temps.push(dir);
  return dir;
}

function machine(): JsonStore {
  process.env.PLEIADES_DATA_DIR = tempDir('pleiades-machine-');
  const store = new JsonStore();
  delete process.env.PLEIADES_DATA_DIR;
  return store;
}

/** Uma pasta de caso plausível: arquivo à vista, subpasta, e os ocultos que importam. */
function seedWorkspace(): string {
  const root = tempDir('pleiades-origem-');
  writeFileSync(join(root, 'dados.csv'), 'a,b\n1,2\n', 'utf8');
  writeFileSync(join(root, '.AGENTS.md'), 'instruções do caso', 'utf8');
  mkdirSync(join(root, 'wiki'), { recursive: true });
  writeFileSync(join(root, 'wiki', 'index.md'), '# Sumário', 'utf8');
  mkdirSync(join(root, '.git'), { recursive: true });
  writeFileSync(join(root, '.git', 'HEAD'), 'ref: refs/heads/main\n', 'utf8');
  mkdirSync(join(root, '.pleiades', 'pasted-images'), { recursive: true });
  writeFileSync(join(root, '.pleiades', 'pasted-images', 'img.png'), 'bytes', 'utf8');
  return root;
}

beforeEach(() => {
  delete process.env.PLEIADES_DATA_DIR;
});

afterEach(() => {
  vi.restoreAllMocks();
  for (const d of temps.splice(0)) rmSync(d, { recursive: true, force: true });
  if (ORIGINAL_DATA_DIR === undefined) delete process.env.PLEIADES_DATA_DIR;
  else process.env.PLEIADES_DATA_DIR = ORIGINAL_DATA_DIR;
});

describe('inspectProjectMove', () => {
  it('aprova pasta existente e vazia', () => {
    const check = inspectProjectMove({ sourcePath: seedWorkspace(), destPath: tempDir('pleiades-destino-') });
    expect(check.ok).toBe(true);
    expect(check.blockers).toEqual([]);
    expect(check.entries).toBe(5); // dados.csv, .AGENTS.md, wiki, .git, .pleiades
    expect(check.size_bytes).toBeGreaterThan(0);
  });

  it('recusa pasta de destino inexistente', () => {
    const check = inspectProjectMove({
      sourcePath: seedWorkspace(),
      destPath: join(tempDir('pleiades-destino-'), 'ainda-nao-existe'),
    });
    expect(check.ok).toBe(false);
    expect(check.blockers.join(' ')).toMatch(/não existe/);
  });

  it('recusa pasta de destino ocupada', () => {
    const dest = tempDir('pleiades-destino-');
    writeFileSync(join(dest, 'coisa-de-outro-caso.txt'), 'x', 'utf8');
    const check = inspectProjectMove({ sourcePath: seedWorkspace(), destPath: dest });
    expect(check.ok).toBe(false);
    expect(check.blockers.join(' ')).toMatch(/não está vazia/);
  });

  it('ignora lixo do sistema operacional ao julgar "vazia"', () => {
    // Uma pasta recém-criada pelo seletor do Finder já nasce com .DS_Store: exigir vazio
    // ao pé da letra quebraria justamente o caminho recomendado ao usuário.
    const dest = tempDir('pleiades-destino-');
    writeFileSync(join(dest, '.DS_Store'), 'x', 'utf8');
    expect(inspectProjectMove({ sourcePath: seedWorkspace(), destPath: dest }).ok).toBe(true);
  });

  it('recusa destino igual à origem ou dentro dela', () => {
    const source = seedWorkspace();
    expect(inspectProjectMove({ sourcePath: source, destPath: source }).blockers.join(' ')).toMatch(
      /já é a pasta do projeto/,
    );
    const inside = join(source, 'wiki');
    expect(inspectProjectMove({ sourcePath: source, destPath: inside }).blockers.join(' ')).toMatch(
      /dentro da pasta do projeto/,
    );
  });

  it('recusa a pasta que JÁ É a raiz de outro projeto, nomeando-o', () => {
    const outro = tempDir('pleiades-outro-caso-');
    const check = inspectProjectMove({
      sourcePath: seedWorkspace(),
      destPath: outro,
      otherProjects: [{ name: 'Caso Beta', root_path: outro }],
    });
    expect(check.ok).toBe(false);
    // Sem o nome, a recusa é um beco sem saída: o usuário não sabe qual projeto soltar.
    expect(check.blockers.join(' ')).toMatch(/"Caso Beta"/);
  });

  it('apenas AVISA quando o destino está dentro da pasta de outro projeto', () => {
    // Organizar casos como subpastas de um guarda-chuva é escolha legítima; o que o usuário
    // precisa é saber que o agente do projeto de fora passa a alcançar estes arquivos.
    const guardaChuva = tempDir('pleiades-guarda-chuva-');
    const dentro = join(guardaChuva, 'caso-novo');
    mkdirSync(dentro, { recursive: true });

    const check = inspectProjectMove({
      sourcePath: seedWorkspace(),
      destPath: dentro,
      otherProjects: [{ name: 'Downloads', root_path: guardaChuva }],
    });

    expect(check.ok).toBe(true);
    expect(check.blockers).toEqual([]);
    expect(check.warnings.join(' ')).toMatch(/dentro do projeto "Downloads"/);
    expect(check.warnings.join(' ')).toMatch(/sigilo/);
  });

  it('nomeia o projeto mais próximo quando há projetos aninhados', () => {
    const externo = tempDir('pleiades-externo-');
    const interno = join(externo, 'interno');
    const dentro = join(interno, 'caso-novo');
    mkdirSync(dentro, { recursive: true });

    const check = inspectProjectMove({
      sourcePath: seedWorkspace(),
      destPath: dentro,
      otherProjects: [
        { name: 'Externo', root_path: externo },
        { name: 'Interno', root_path: interno },
      ],
    });

    expect(check.warnings.join(' ')).toMatch(/"Interno"/);
    expect(check.warnings.join(' ')).not.toMatch(/"Externo"/);
  });

  it('resolve `~` ao comparar com as raízes dos outros projetos', () => {
    // O caso real que motivou isto: um projeto gravado como `~/Downloads` (com til, como o
    // usuário digitou) precisa casar com um destino absoluto dentro de /Users/<eu>/Downloads.
    const home = tempDir('pleiades-home-');
    const dentro = join(home, 'Downloads', 'caso-novo');
    mkdirSync(dentro, { recursive: true });
    vi.spyOn(os, 'homedir').mockReturnValue(home);

    const check = inspectProjectMove({
      sourcePath: seedWorkspace(),
      destPath: dentro,
      otherProjects: [{ name: 'Guarda-chuva', root_path: '~/Downloads' }],
    });

    expect(check.warnings.join(' ')).toMatch(/"Guarda-chuva"/);
  });

  it('recusa enquanto há turno ou rotina em andamento', () => {
    const args = { sourcePath: seedWorkspace(), destPath: tempDir('pleiades-destino-') };
    expect(inspectProjectMove({ ...args, busySessions: 2 }).blockers.join(' ')).toMatch(/turno em andamento/);
    expect(inspectProjectMove({ ...args, busyBatchRuns: 1 }).blockers.join(' ')).toMatch(/rotina\(s\) em execução/);
  });

  it('avisa (sem bloquear) quando o projeto é worktree/submódulo Git', () => {
    const source = tempDir('pleiades-origem-');
    writeFileSync(join(source, '.git'), 'gitdir: /outro/lugar/.git/worktrees/caso\n', 'utf8');
    const check = inspectProjectMove({ sourcePath: source, destPath: tempDir('pleiades-destino-') });
    expect(check.ok).toBe(true);
    expect(check.warnings.join(' ')).toMatch(/worktree/);
  });
});

describe('moveProjectTree', () => {
  it('leva o conteúdo inteiro, ocultos inclusive, e remove a pasta antiga', () => {
    const source = seedWorkspace();
    const dest = tempDir('pleiades-destino-');

    const outcome = moveProjectTree(source, dest);

    expect(outcome.strategy).toBe('rename'); // mesmo tmpdir = mesmo volume
    expect(outcome.entries).toBe(5);
    expect(outcome.warnings).toEqual([]);
    expect(readFileSync(join(dest, 'dados.csv'), 'utf8')).toBe('a,b\n1,2\n');
    expect(readFileSync(join(dest, '.AGENTS.md'), 'utf8')).toBe('instruções do caso');
    expect(readFileSync(join(dest, 'wiki', 'index.md'), 'utf8')).toBe('# Sumário');
    expect(existsSync(join(dest, '.git', 'HEAD'))).toBe(true);
    expect(existsSync(join(dest, '.pleiades', 'pasted-images', 'img.png'))).toBe(true);
    expect(existsSync(source)).toBe(false);
  });

  it('devolve tudo para a origem quando um item não consegue mudar de lugar', () => {
    // Destino com uma subpasta NÃO vazia de mesmo nome: `rename` falha com ENOTEMPTY.
    // A vistoria recusaria esse destino; aqui o alvo é a garantia de baixo nível — se
    // falhar no meio, o caso não fica partido entre duas pastas.
    const source = seedWorkspace();
    const dest = tempDir('pleiades-destino-');
    mkdirSync(join(dest, 'wiki'), { recursive: true });
    writeFileSync(join(dest, 'wiki', 'ocupado.md'), 'x', 'utf8');

    expect(() => moveProjectTree(source, dest)).toThrow(/continuam em/);

    expect(readdirSync(source).sort()).toEqual(['.AGENTS.md', '.git', '.pleiades', 'dados.csv', 'wiki']);
    expect(readFileSync(join(source, 'wiki', 'index.md'), 'utf8')).toBe('# Sumário');
    expect(readFileSync(join(dest, 'wiki', 'ocupado.md'), 'utf8')).toBe('x');
  });
});

describe('applyProjectMoveToStore', () => {
  it('reaponta o projeto e rederiva o absoluto das wikis, sem tocar nas conversas', () => {
    const store = machine();
    const source = seedWorkspace();
    const dest = tempDir('pleiades-destino-');

    const project = store.createProject({
      name: 'Caso Alfa',
      root_path: source,
      secrecy_profile: 'local_strict',
      permission_profile: 'conservative',
      git_policy: 'manual',
    });
    const session = store.createSession({ project_id: project.project_id, title: 'Conversa' });
    store.addKnowledgeBundle({
      bundle_id: 'kb_wiki',
      project_id: project.project_id,
      workspace_id: null,
      name: 'Wiki do caso',
      root_path: join(source, 'wiki'),
      root_relative_path: 'wiki',
      entry_file: 'index.md',
      default_active: true,
      doc_count: 1,
      validation: { status: 'unvalidated', issues: [], validated_at: null },
      registered_at: new Date().toISOString(),
    });
    store.addKnowledgeBundle({
      bundle_id: 'kb_raiz',
      project_id: project.project_id,
      workspace_id: null,
      name: 'Wiki na raiz',
      root_path: source,
      root_relative_path: '',
      entry_file: 'index.md',
      default_active: false,
      doc_count: 0,
      validation: { status: 'unvalidated', issues: [], validated_at: null },
      registered_at: new Date().toISOString(),
    });

    const outcome = applyProjectMoveToStore(store, project.project_id, dest);

    expect(outcome.project.root_path).toBe(dest);
    expect(outcome.knowledgeBundles).toBe(2);
    expect(store.getProject(project.project_id)?.root_path).toBe(dest);

    const bundles = store.listKnowledgeBundles(project.project_id);
    expect(bundles.find((b) => b.bundle_id === 'kb_wiki')?.root_path).toBe(join(dest, 'wiki'));
    expect(bundles.find((b) => b.bundle_id === 'kb_raiz')?.root_path).toBe(dest);
    // O relativo é a verdade e não muda; o absoluto é conveniência local rederivada.
    expect(bundles.find((b) => b.bundle_id === 'kb_wiki')?.root_relative_path).toBe('wiki');

    // A conversa não mora na pasta: mudar de pasta não pode tocá-la.
    expect(store.getSession(session.session_id)?.project_id).toBe(project.project_id);
    expect(store.listSessions()).toHaveLength(1);
  });
});
