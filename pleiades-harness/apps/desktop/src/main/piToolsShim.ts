/**
 * Gestão da extensão-shim de ferramentas do Pi (F7 — feature-f7-ferramentas.md §3).
 *
 * O harness é quem escreve no agent dir isolado: a extensão genérica `pleiades-tools.ts`
 * (fonte em pleiadesToolsExtension.ts, importada como texto via ?raw) e um registro JSON
 * por sessão com as ferramentas habilitadas para o turno. O caminho do registro chega ao
 * shim via env `PLEIADES_TOOLS_REGISTRY` no spawn do Pi.
 */
import { mkdirSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import type { ToolRegistryEntry, ToolRegistryFile } from '@pleiades/contracts';
import { piConfigDir } from './piRuntime';
import shimSource from './pleiadesToolsExtension.ts?raw';

const REGISTRY_MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;

function extensionsDir(): string {
  return join(piConfigDir(), 'extensions');
}

function registriesDir(): string {
  return join(piConfigDir(), 'tool-registries');
}

/**
 * Garante que a extensão instalada é exatamente a fonte embutida nesta versão do app.
 * Regrava apenas quando o conteúdo difere (o header `pleiades-shim-version` muda a cada
 * revisão relevante da fonte). Best-effort: falha aqui não pode derrubar um turno.
 */
export function ensureToolsExtension(): void {
  try {
    const dir = extensionsDir();
    mkdirSync(dir, { recursive: true });
    const target = join(dir, 'pleiades-tools.ts');
    let current: string | null = null;
    try {
      current = readFileSync(target, 'utf8');
    } catch {
      /* ainda não existe */
    }
    if (current === shimSource) return;
    writeFileSync(target, shimSource, 'utf8');
  } catch (err) {
    console.error(`[pleiades] falha ao instalar extensão de ferramentas: ${(err as Error).message}`);
  }
}

/**
 * Grava o registro de ferramentas da sessão para o próximo turno e retorna seu caminho.
 * Sempre grava — inclusive vazio — para que um arquivo antigo nunca ressuscite
 * ferramentas desabilitadas na thread.
 */
export function writeSessionToolRegistry(
  sessionId: string,
  workspaceRoot: string,
  tools: ToolRegistryEntry[],
): string {
  const dir = registriesDir();
  mkdirSync(dir, { recursive: true });
  const file = join(dir, `${sessionId}.json`);
  const registry: ToolRegistryFile = { version: 1, workspace_root: workspaceRoot, tools };
  writeFileSync(file, `${JSON.stringify(registry, null, 2)}\n`, 'utf8');
  return file;
}

/** Poda best-effort de registros de sessões antigas (chamada no startup do backend). */
export function pruneToolRegistries(): void {
  try {
    const dir = registriesDir();
    const now = Date.now();
    for (const name of readdirSync(dir)) {
      if (!name.endsWith('.json')) continue;
      const file = join(dir, name);
      try {
        if (now - statSync(file).mtimeMs > REGISTRY_MAX_AGE_MS) rmSync(file, { force: true });
      } catch {
        /* ignorar arquivo problemático */
      }
    }
  } catch {
    /* dir ainda não existe */
  }
}
