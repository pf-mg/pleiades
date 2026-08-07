/**
 * Mudar a pasta de um projeto (node-only; importado só pelo processo main).
 *
 * O caso não mora na pasta: conversas, mensagens e auditoria estão em `~/.pleiades`. O que
 * a pasta guarda são os arquivos do workspace, o `.AGENTS.md`, o `.git` e o `.pleiades/`
 * das imagens coladas — tudo isso viaja junto sem reescrita, porque o resto do registro é
 * relativo (`DataSource.relative_path`, `KnowledgeBundle.root_relative_path`). Sobram dois
 * absolutos: `Project.root_path` e o `root_path` derivado das wikis. Mover é levar os bytes
 * e trocar esses dois.
 *
 * Duas estratégias, escolhidas pelo volume do destino:
 *
 * - **mesmo volume** → `rename` por item do topo. É atômico item a item e instantâneo; se
 *   um falhar no meio, os já movidos voltam.
 * - **volumes diferentes** → copiar tudo, conferir, e só então apagar a origem. `rename`
 *   entre dispositivos falha com EXDEV, e uma cópia interrompida não pode custar o caso:
 *   a origem só some depois que o destino está completo.
 *
 * A pasta de destino precisa existir e estar vazia — a decisão é do usuário (é ele quem a
 * escolhe no seletor, que também sabe criá-la), e recusar pasta ocupada evita misturar um
 * caso com o que já estava lá.
 */
import fs from 'node:fs';
import path from 'node:path';
import type { KnowledgeBundle, Project, ProjectMoveCheck } from '@pleiades/contracts';
import { resolveRoot } from './fs-workspace';

/**
 * Arquivos que o sistema operacional cria sozinho ao só *olhar* uma pasta. Uma pasta recém
 * criada no seletor do Finder já nasce com `.DS_Store`; exigir vazio ao pé da letra tornaria
 * o fluxo impossível justo no caminho recomendado.
 */
const OS_NOISE = new Set(['.DS_Store', 'Thumbs.db', 'desktop.ini']);

/** Teto da varredura de medição: pasta de caso é grande, mas o pré-voo não pode travar a UI. */
const MEASURE_LIMIT = 200_000;

export interface ProjectMoveInspectInput {
  /** `Project.root_path` como está gravado (pode vir com `~`). */
  sourcePath: string;
  /** Pasta escolhida pelo usuário. */
  destPath: string;
  /**
   * Os demais projetos desta máquina, com nome — o nome é o que torna a recusa acionável.
   * "A pasta é de outro projeto" sem dizer qual não ajuda ninguém a resolver, ainda mais
   * quando o projeto dono é uma pasta ampla (uma `~/Downloads` da vida) e o usuário nem
   * lembra que a registrou.
   */
  otherProjects?: { name: string; root_path: string }[];
  /** Conversas deste projeto com turno em andamento — o Pi está com a pasta antiga como cwd. */
  busySessions?: number;
  /** Rotinas/lotes em execução no projeto, pelo mesmo motivo. */
  busyBatchRuns?: number;
}

interface TreeMeasure {
  entries: number;
  bytes: number;
  /** A varredura parou no teto: `bytes` é piso, não total. */
  truncated: boolean;
}

/** Soma tamanho e conta itens do topo. Não segue symlink (o link viaja como link). */
function measureTree(dir: string): TreeMeasure {
  let bytes = 0;
  let visited = 0;
  let truncated = false;

  const walk = (current: string): void => {
    if (truncated) return;
    let entries: fs.Dirent[];
    try {
      entries = fs.readdirSync(current, { withFileTypes: true });
    } catch {
      return; // pasta ilegível conta como zero; o move em si vai reclamar com o erro real
    }
    for (const entry of entries) {
      if (++visited > MEASURE_LIMIT) {
        truncated = true;
        return;
      }
      const full = path.join(current, entry.name);
      if (entry.isDirectory()) {
        walk(full);
      } else if (entry.isFile()) {
        try {
          bytes += fs.statSync(full).size;
        } catch {
          /* arquivo sumiu entre o readdir e o stat — não é motivo para falhar a vistoria */
        }
      }
    }
  };

  walk(dir);
  let top = 0;
  try {
    top = fs.readdirSync(dir).length;
  } catch {
    /* já tratado como bloqueio pela vistoria */
  }
  return { entries: top, bytes, truncated };
}

/** `child` está dentro de `parent`? Compara caminhos já resolvidos. */
function isInside(child: string, parent: string): boolean {
  const rel = path.relative(parent, child);
  return rel !== '' && !rel.startsWith('..') && !path.isAbsolute(rel);
}

function sameVolume(a: string, b: string): boolean {
  try {
    return fs.statSync(a).dev === fs.statSync(b).dev;
  } catch {
    return false;
  }
}

function writable(dir: string): boolean {
  try {
    fs.accessSync(dir, fs.constants.W_OK);
    return true;
  } catch {
    return false;
  }
}

function isDir(p: string): boolean {
  try {
    return fs.statSync(p).isDirectory();
  } catch {
    return false;
  }
}

/**
 * Pré-voo: diz o que vai acontecer e o que impede. Não escreve nada — é o que a UI mostra
 * antes de o usuário confirmar, no mesmo espírito do preview do pacote de projeto.
 */
export function inspectProjectMove(input: ProjectMoveInspectInput): ProjectMoveCheck {
  const source = resolveRoot(input.sourcePath);
  const dest = resolveRoot(input.destPath);
  const blockers: string[] = [];
  const warnings: string[] = [];

  const sourceExists = fs.existsSync(source);
  if (!sourceExists) {
    blockers.push(`A pasta atual do projeto não existe mais: ${source}`);
  } else if (!isDir(source)) {
    blockers.push(`O caminho atual do projeto não é uma pasta: ${source}`);
  } else if (!writable(source)) {
    blockers.push('Sem permissão de escrita na pasta atual — mover exige poder retirar os arquivos dela.');
  }

  if (dest === source) {
    blockers.push('A pasta escolhida já é a pasta do projeto.');
  } else if (isInside(dest, source)) {
    blockers.push('A pasta de destino está dentro da pasta do projeto — escolha uma fora dela.');
  } else if (!fs.existsSync(dest)) {
    blockers.push(`A pasta de destino não existe: ${dest}. Crie-a (o seletor cria) e escolha-a.`);
  } else if (!isDir(dest)) {
    blockers.push(`O destino não é uma pasta: ${dest}`);
  } else if (!writable(dest)) {
    blockers.push('Sem permissão de escrita na pasta de destino.');
  } else {
    const occupants = fs.readdirSync(dest).filter((name) => !OS_NOISE.has(name));
    if (occupants.length > 0) {
      blockers.push(
        `A pasta de destino não está vazia (${occupants.length} item(ns)). Escolha uma pasta vazia — misturar dois casos na mesma pasta não é reversível.`,
      );
    }
    // Dois casos bem diferentes, tratados de formas diferentes.
    //
    // Ser EXATAMENTE a raiz de outro projeto é recusa: dois casos passariam a dividir a
    // mesma pasta, com dois `root_path` iguais no registro. Não há como desfazer depois
    // qual arquivo era de quem.
    //
    // Ficar DENTRO da pasta de outro projeto é decisão do usuário, não erro. Ele pode estar
    // organizando casos como subpastas de um guarda-chuva — mas precisa saber o que isso
    // significa: o workspace do projeto de fora é o limite de leitura e escrita do agente
    // dele, então o caso movido passa a ser visível e alterável de lá, sob o sigilo de lá.
    const others = (input.otherProjects ?? []).map((p) => ({ name: p.name, root: resolveRoot(p.root_path) }));
    const sameRoot = others.find((p) => p.root === dest);
    if (sameRoot) {
      blockers.push(`A pasta de destino é a pasta do projeto "${sameRoot.name}". Dois projetos não podem dividir a mesma pasta.`);
    } else {
      // O mais próximo (caminho mais longo) é o dono efetivo do que está ali.
      const container = others
        .filter((p) => isInside(dest, p.root))
        .sort((a, b) => b.root.length - a.root.length)[0];
      if (container) {
        warnings.push(
          `A pasta de destino fica dentro do projeto "${container.name}" (${container.root}). O agente daquele projeto passa a enxergar, ler e escrever os arquivos deste — e sob o perfil de sigilo daquele projeto, não deste.`,
        );
      }
    }
  }

  const busy = input.busySessions ?? 0;
  if (busy > 0) {
    blockers.push(
      `${busy} conversa(s) deste projeto com turno em andamento. O agente está trabalhando na pasta atual — pare a geração e tente de novo.`,
    );
  }
  const busyRuns = input.busyBatchRuns ?? 0;
  if (busyRuns > 0) {
    blockers.push(`${busyRuns} rotina(s) em execução neste projeto. Aguarde ou interrompa antes de mover.`);
  }

  const measure = sourceExists && isDir(source) ? measureTree(source) : { entries: 0, bytes: 0, truncated: false };
  const same = sourceExists && isDir(dest) ? sameVolume(source, dest) : true;

  if (measure.truncated) {
    warnings.push('Pasta muito grande para medir por inteiro — o tamanho abaixo é um piso, não o total.');
  }
  if (!same && blockers.length === 0) {
    warnings.push(
      'O destino está em outro volume: a mudança será por cópia e pode demorar. A pasta de origem só é apagada depois que a cópia é conferida.',
    );
  }
  // `.git` como ARQUIVO é ponteiro de worktree/submódulo e guarda o gitdir em caminho
  // absoluto — sai daqui apontando para o lugar errado. Aviso, não bloqueio: quem usa
  // worktree sabe reapontar, e o resto do caso continua íntegro.
  if (sourceExists) {
    try {
      if (fs.statSync(path.join(source, '.git')).isFile()) {
        warnings.push(
          'Este projeto é um worktree/submódulo Git (`.git` é um arquivo com caminho absoluto). Depois de mover, o vínculo com o repositório principal precisa ser reapontado à mão.',
        );
      }
    } catch {
      /* sem .git, ou repositório normal (diretório) — nada a avisar */
    }
  }

  return {
    source_path: source,
    dest_path: dest,
    ok: blockers.length === 0,
    blockers,
    warnings,
    same_volume: same,
    entries: measure.entries,
    size_bytes: measure.bytes,
  };
}

export interface MoveTreeOutcome {
  strategy: 'rename' | 'copy';
  /** Itens do topo que mudaram de lugar. */
  entries: number;
  /** Ressalvas não fatais (ex.: a pasta de origem não pôde ser removida no fim). */
  warnings: string[];
}

/**
 * Leva o conteúdo de `source` para `dest`. Pressupõe a vistoria feita: aqui só se move.
 *
 * Move o CONTEÚDO, não a pasta: `rename(source, dest)` sobre uma pasta existente é POSIX
 * mas falha no Windows, e a semântica escolhida ("destino já existe e está vazio") pede
 * item a item de qualquer jeito.
 */
export function moveProjectTree(sourcePath: string, destPath: string): MoveTreeOutcome {
  const source = resolveRoot(sourcePath);
  const dest = resolveRoot(destPath);
  const names = fs.readdirSync(source);
  const strategy: 'rename' | 'copy' = sameVolume(source, dest) ? 'rename' : 'copy';
  const warnings: string[] = [];

  if (strategy === 'rename') {
    const moved: string[] = [];
    try {
      for (const name of names) {
        fs.renameSync(path.join(source, name), path.join(dest, name));
        moved.push(name);
      }
    } catch (err) {
      // Desfaz o que já saiu. Rollback é best-effort de propósito: se ele também falhar,
      // o erro que importa é o original, e a mensagem diz onde os arquivos ficaram.
      for (const name of moved.reverse()) {
        try {
          fs.renameSync(path.join(dest, name), path.join(source, name));
        } catch {
          warnings.push(`"${name}" ficou em ${dest} e não pôde voltar para ${source}.`);
        }
      }
      throw new Error(
        `Falha ao mover: ${(err as Error).message}. Nada foi perdido: os arquivos continuam em ${source}.` +
          (warnings.length > 0 ? ` Exceções: ${warnings.join(' ')}` : ''),
      );
    }
  } else {
    // Copia tudo primeiro. A origem só é tocada depois que cada item está no destino —
    // uma cópia interrompida no meio deixa lixo no destino, nunca um caso pela metade.
    try {
      for (const name of names) {
        fs.cpSync(path.join(source, name), path.join(dest, name), {
          recursive: true,
          preserveTimestamps: true,
          verbatimSymlinks: true,
          errorOnExist: true,
          force: false,
        });
      }
      for (const name of names) {
        if (!fs.existsSync(path.join(dest, name))) throw new Error(`"${name}" não chegou ao destino`);
      }
    } catch (err) {
      for (const name of names) {
        try {
          fs.rmSync(path.join(dest, name), { recursive: true, force: true });
        } catch {
          warnings.push(`Restou "${name}" em ${dest} — remova à mão.`);
        }
      }
      throw new Error(
        `Falha ao copiar para o destino: ${(err as Error).message}. O projeto continua em ${source}.` +
          (warnings.length > 0 ? ` ${warnings.join(' ')}` : ''),
      );
    }
    for (const name of names) {
      try {
        fs.rmSync(path.join(source, name), { recursive: true, force: true });
      } catch {
        warnings.push(`A cópia de "${name}" ficou também em ${source} — apague à mão depois de conferir.`);
      }
    }
  }

  // A pasta vazia que sobrou não faz falta, mas falhar aqui não desfaz a mudança: ela já
  // aconteceu, e o projeto já está inteiro no destino.
  try {
    fs.rmdirSync(source);
  } catch {
    warnings.push(`A pasta antiga (${source}) não pôde ser removida — apague-a à mão se estiver vazia.`);
  }

  return { strategy, entries: names.length, warnings };
}

/** O mínimo do store que a mudança de pasta toca. */
export interface ProjectMoveStore {
  updateProject(id: string, patch: Partial<Project>): Project;
  listKnowledgeBundles(projectId: string): KnowledgeBundle[];
  addKnowledgeBundle(bundle: KnowledgeBundle): KnowledgeBundle;
}

export interface ProjectMoveRegistryOutcome {
  project: Project;
  knowledgeBundles: number;
}

/**
 * Reaponta o registro para a pasta nova. O absoluto das wikis é rederivado do relativo —
 * o mesmo cálculo que a importação de pacote faz ao adotar um caso numa máquina nova, e
 * pela mesma razão: `root_relative_path` é a verdade, o absoluto é conveniência local.
 */
export function applyProjectMoveToStore(
  store: ProjectMoveStore,
  projectId: string,
  destPath: string,
): ProjectMoveRegistryOutcome {
  const dest = resolveRoot(destPath);
  const project = store.updateProject(projectId, { root_path: dest });

  const bundles = store.listKnowledgeBundles(projectId);
  for (const bundle of bundles) {
    const rel = bundle.root_relative_path;
    store.addKnowledgeBundle({
      ...bundle,
      root_path: rel ? path.join(dest, ...rel.split('/')) : dest,
    });
  }

  return { project, knowledgeBundles: bundles.length };
}
