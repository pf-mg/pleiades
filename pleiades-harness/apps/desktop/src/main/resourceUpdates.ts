/**
 * resourceUpdates — checagem barata de atualizações (F18, `feature-f18-atualizacoes.md` §4).
 *
 * Responde "há atualização?" **sem baixar pacote**: registro npm para origens npm, hash
 * local para origens de pasta e `git ls-remote` contra o commit gravado na instalação para
 * origens Git. Atualizar continua sendo `applyPiUpdate`/`updateSkillPackage` — aqui nada
 * escreve em disco.
 *
 * Duas disciplinas herdadas do `piUpdater`: nenhuma função lança (falha de item vira
 * `check_failed` com `detail` acionável) e toda ida à rede tem timeout. `pinned` e
 * `no_source` são estados normais de uma origem, não erros — misturá-los com falha faria a
 * aba mostrar uma lista de problemas inexistentes.
 */
import { execFile } from 'node:child_process';
import { type Stats, statSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { promisify } from 'node:util';
import type {
  PiRuntimeUpdateInfo,
  ResourceUpdateEntry,
  ResourceUpdatesReport,
  SkillPackage,
} from '@pleiades/contracts';
import { hashPackageDir, parseGitLocation } from '@pleiades/project-store/json-store';
import { runWithConcurrency } from './batchPool';
import { augmentedPath } from './piHarness';

const run = promisify(execFile);

const NETWORK_TIMEOUT_MS = 10_000;
/** Verificar N skills não pode virar uma rajada contra o registro npm nem contra o Git. */
const CHECK_CONCURRENCY = 4;

export interface UpdateCheckDeps {
  /** Versão publicada de `name` na tag dada. Rejeita em falha de rede ou 404. */
  npmVersion(name: string, tag: string): Promise<string>;
  /** SHA do ref remoto (`null` = HEAD do branch padrão). Rejeita se o repositório não responde. */
  remoteCommit(url: string, ref: string | null): Promise<string>;
  /** Hash determinístico do conteúdo de uma pasta — a mesma função usada na instalação. */
  hashDir(dir: string): string;
  now(): string;
}

/* ── Origem npm ──────────────────────────────────────────────────────────── */

/** `nome`, `nome@1.2.3`, `@escopo/nome`, `@escopo/nome@next` → nome + spec. */
export function parseNpmSpec(location: string): { name: string; spec: string | null } {
  const trimmed = location.trim();
  const at = trimmed.lastIndexOf('@');
  // `at === 0` é o `@` de escopo, não separador de versão.
  if (at > 0) return { name: trimmed.slice(0, at), spec: trimmed.slice(at + 1) || null };
  return { name: trimmed, spec: null };
}

const EXACT_VERSION = /^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)*$/;
const DIST_TAG = /^[A-Za-z][\w.-]*$/;

/* ── Uma entrada por skill ───────────────────────────────────────────────── */

function entry(pkg: SkillPackage, patch: Partial<ResourceUpdateEntry>): ResourceUpdateEntry {
  return {
    kind: 'skill',
    id: pkg.skill_package_id,
    name: pkg.name,
    installed_version: pkg.version,
    available_version: null,
    status: 'check_failed',
    source: pkg.source,
    ...patch,
  };
}

/** Verifica uma skill. Nunca lança: toda falha vira `check_failed` com `detail`. */
export async function checkSkillUpdate(pkg: SkillPackage, deps: UpdateCheckDeps): Promise<ResourceUpdateEntry> {
  const source = pkg.source;
  if (!source || !source.location.trim()) {
    return entry(pkg, {
      status: 'no_source',
      detail:
        'Sem origem registrada (instalada antes deste recurso, ou vinda de um pacote). ' +
        'Informe a origem uma vez em Skills & Ferramentas para habilitar a verificação.',
    });
  }

  try {
    if (source.kind === 'folder') return await checkFolder(pkg, source.location, deps);
    if (source.kind === 'npm') return await checkNpm(pkg, source.location, deps);
    return await checkGit(pkg, source.location, source.commit ?? null, deps);
  } catch (err) {
    return entry(pkg, { status: 'check_failed', detail: (err as Error).message });
  }
}

async function checkFolder(pkg: SkillPackage, location: string, deps: UpdateCheckDeps): Promise<ResourceUpdateEntry> {
  const trimmed = location.trim();
  const src = trimmed.startsWith('~') ? join(homedir(), trimmed.slice(1)) : trimmed;
  if (!pkg.hash) {
    return entry(pkg, {
      status: 'check_failed',
      detail: 'Instalação sem hash registrado; atualize uma vez para habilitar a verificação.',
    });
  }
  // `hashPackageDir` não lança com pasta ausente: devolve o hash do vazio. Sem checar antes,
  // uma origem apagada apareceria como "atualização disponível" — o pior falso positivo
  // possível, porque atualizar a partir dela destruiria a instalação boa.
  let stat: Stats;
  try {
    stat = statSync(src);
  } catch {
    return entry(pkg, { status: 'check_failed', detail: `Pasta de origem não encontrada: ${src}` });
  }
  if (!stat.isDirectory()) {
    return entry(pkg, { status: 'check_failed', detail: `A origem registrada não é uma pasta: ${src}` });
  }

  let current: string;
  try {
    current = deps.hashDir(src);
  } catch (err) {
    return entry(pkg, {
      status: 'check_failed',
      detail: `Pasta de origem inacessível (${src}): ${(err as Error).message}`,
    });
  }
  return current === pkg.hash
    ? entry(pkg, { status: 'up_to_date', available_version: pkg.version })
    : entry(pkg, {
        status: 'update_available',
        detail: 'O conteúdo da pasta de origem difere do que está instalado.',
      });
}

async function checkNpm(pkg: SkillPackage, location: string, deps: UpdateCheckDeps): Promise<ResourceUpdateEntry> {
  const { name, spec } = parseNpmSpec(location);
  if (!name) return entry(pkg, { status: 'check_failed', detail: `Origem npm sem nome de pacote: "${location}"` });

  if (spec && EXACT_VERSION.test(spec)) {
    return entry(pkg, {
      status: 'pinned',
      available_version: spec,
      detail: `Origem fixada na versão ${spec}; mude a origem para acompanhar versões novas.`,
    });
  }
  if (spec && !DIST_TAG.test(spec)) {
    return entry(pkg, {
      status: 'check_failed',
      detail: `Origem npm com faixa de versão ("${spec}"): a verificação só resolve versão exata ou tag.`,
    });
  }

  const latest = await deps.npmVersion(name, spec ?? 'latest');
  return latest === pkg.version
    ? entry(pkg, { status: 'up_to_date', available_version: latest })
    : entry(pkg, { status: 'update_available', available_version: latest });
}

async function checkGit(
  pkg: SkillPackage,
  location: string,
  commit: string | null,
  deps: UpdateCheckDeps,
): Promise<ResourceUpdateEntry> {
  const { url, ref } = parseGitLocation(location);
  if (!commit) {
    return entry(pkg, {
      status: 'check_failed',
      detail: 'Origem Git sem commit registrado; atualize uma vez para habilitar a verificação.',
    });
  }
  const remote = await deps.remoteCommit(url, ref);
  return remote === commit
    ? entry(pkg, { status: 'up_to_date', available_version: shortSha(commit) })
    : entry(pkg, {
        status: 'update_available',
        available_version: shortSha(remote),
        detail: `Commit novo no repositório (instalado ${shortSha(commit)}).`,
      });
}

function shortSha(sha: string): string {
  return sha.slice(0, 7);
}

/* ── Runtime Pi ──────────────────────────────────────────────────────────── */

export function piEntry(info: PiRuntimeUpdateInfo): ResourceUpdateEntry {
  const base: ResourceUpdateEntry = {
    kind: 'pi_runtime',
    id: 'pi',
    name: 'Runtime Pi',
    installed_version: info.activeVersion ?? '—',
    available_version: info.latestVersion,
    status: 'up_to_date',
  };
  if (info.checkError) return { ...base, status: 'check_failed', detail: info.checkError };
  if (!info.activeVersion) {
    return { ...base, status: 'check_failed', detail: 'Runtime Pi não resolvido nesta máquina.' };
  }
  if (info.latestVersion && info.latestVersion !== info.activeVersion) {
    return { ...base, status: 'update_available' };
  }
  return base;
}

/* ── Relatório ───────────────────────────────────────────────────────────── */

export const defaultUpdateCheckDeps: UpdateCheckDeps = {
  async npmVersion(name, tag) {
    const url = `https://registry.npmjs.org/${encodeURIComponent(name)}/${encodeURIComponent(tag)}`;
    const res = await fetch(url, { signal: AbortSignal.timeout(NETWORK_TIMEOUT_MS) });
    if (res.status === 404) throw new Error(`Pacote "${name}" (tag ${tag}) não existe no registro npm.`);
    if (!res.ok) throw new Error(`Registro npm respondeu ${res.status} para "${name}".`);
    const data = (await res.json()) as { version?: unknown };
    if (typeof data.version !== 'string') throw new Error(`Resposta do registro npm sem campo version para "${name}".`);
    return data.version;
  },
  async remoteCommit(url, ref) {
    const args = ['ls-remote', url, ...(ref ? [ref] : ['HEAD'])];
    let stdout: string;
    try {
      ({ stdout } = await run('git', args, {
        timeout: NETWORK_TIMEOUT_MS,
        env: { ...process.env, PATH: augmentedPath(), GIT_TERMINAL_PROMPT: '0' },
      }));
    } catch (err) {
      throw new Error(`Não foi possível consultar o repositório: ${firstLine((err as Error).message)}`);
    }
    const lines = stdout.split(/\r?\n/).filter((l) => l.trim());
    const first = lines[0];
    if (!first) throw new Error(`O repositório não expõe o ref "${ref ?? 'HEAD'}".`);
    // Tag anotada expõe duas linhas; `^{}` é o commit que o clone materializa.
    const line = lines.find((l) => l.trimEnd().endsWith('^{}')) ?? first;
    const sha = line.split(/\s+/)[0]?.trim() ?? '';
    if (!/^[0-9a-f]{40}$/i.test(sha)) throw new Error('Resposta inesperada do `git ls-remote`.');
    return sha;
  },
  hashDir: hashPackageDir,
  now: () => new Date().toISOString(),
};

function firstLine(message: string): string {
  return message.split(/\r?\n/).find((l) => l.trim()) ?? message;
}

/**
 * Relatório completo: runtime Pi + uma linha por skill instalada. O Pi é verificado em
 * paralelo com as skills, e a lista sai na ordem "Pi primeiro, skills por nome" — a mesma
 * ordem em que a aba as aplica no lote (o Pi é aplicado por último; ver §8).
 */
export async function buildUpdatesReport(
  skills: readonly SkillPackage[],
  checkPi: () => Promise<PiRuntimeUpdateInfo>,
  deps: UpdateCheckDeps = defaultUpdateCheckDeps,
): Promise<ResourceUpdatesReport> {
  const skillEntries = new Array<ResourceUpdateEntry>(skills.length);

  const piPromise = checkPi().then(piEntry, (err: Error): ResourceUpdateEntry => ({
    kind: 'pi_runtime',
    id: 'pi',
    name: 'Runtime Pi',
    installed_version: '—',
    available_version: null,
    status: 'check_failed',
    detail: err.message,
  }));

  const indexed = skills.map((pkg, index) => ({ pkg, index }));
  const skillsPromise = runWithConcurrency(indexed, CHECK_CONCURRENCY, async ({ pkg, index }) => {
    skillEntries[index] = await checkSkillUpdate(pkg, deps);
  });

  const [pi] = await Promise.all([piPromise, skillsPromise]);
  return { checked_at: deps.now(), entries: [pi, ...skillEntries] };
}
