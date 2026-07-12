/**
 * Cofre de segredos de ferramentas (F7 — configuração global de ferramentas).
 *
 * Espelha a disciplina do auth.json do Pi (piRuntime.ts): arquivo com mode 600 no dir
 * isolado, gravação write-only através do IPC (o renderer só enxerga "configurado ✓"),
 * e leitura de valores restrita ao main — exclusivamente para injetar env
 * `PLEIADES_TOOL_<NOME>_<CAMPO>` no spawn do Pi (piHarness). Valores nunca em logs.
 */
import { chmodSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { piConfigDir } from './piRuntime';

type SecretsFile = Record<string, Record<string, string>>;

function secretsPath(): string {
  return join(piConfigDir(), 'tool-secrets.json');
}

function readSecrets(): SecretsFile {
  try {
    const parsed = JSON.parse(readFileSync(secretsPath(), 'utf8')) as unknown;
    if (parsed && typeof parsed === 'object') return parsed as SecretsFile;
  } catch {
    /* ausente ou malformado — começa vazio */
  }
  return {};
}

function writeSecrets(data: SecretsFile): void {
  mkdirSync(piConfigDir(), { recursive: true });
  writeFileSync(secretsPath(), `${JSON.stringify(data, null, 2)}\n`, { mode: 0o600 });
  try {
    chmodSync(secretsPath(), 0o600);
  } catch {
    /* best-effort em sistemas sem suporte a chmod */
  }
}

/**
 * Grava/remove segredos de uma ferramenta: string não vazia grava; null/'' remove;
 * campos omitidos são preservados. Não retorna valores.
 */
export function setToolSecrets(toolId: string, secrets: Record<string, string | null>): void {
  const data = readSecrets();
  const current = { ...(data[toolId] ?? {}) };
  for (const [field, value] of Object.entries(secrets)) {
    const trimmed = value?.trim();
    if (trimmed) current[field] = trimmed;
    else delete current[field];
  }
  if (Object.keys(current).length > 0) data[toolId] = current;
  else delete data[toolId];
  writeSecrets(data);
}

/** Quais dos campos informados têm valor gravado (sem expor valores) — para a UI. */
export function toolSecretsSet(toolId: string, fields: string[]): Record<string, boolean> {
  const current = readSecrets()[toolId] ?? {};
  const out: Record<string, boolean> = {};
  for (const field of fields) out[field] = typeof current[field] === 'string' && current[field].length > 0;
  return out;
}

/** Valores para o spawn do Pi (piHarness) — único ponto de leitura dos valores reais. */
export function getToolSecretsForSpawn(toolId: string): Record<string, string> {
  return { ...(readSecrets()[toolId] ?? {}) };
}

/** Limpeza ao desinstalar a ferramenta. */
export function deleteToolSecrets(toolId: string): void {
  const data = readSecrets();
  if (!(toolId in data)) return;
  delete data[toolId];
  writeSecrets(data);
}
