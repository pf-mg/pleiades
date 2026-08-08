/**
 * Harness settings + credential storage (node-only). Reads ~/.pleiades/settings.json with env
 * overrides. The Node Token and Application API Key are secrets: the production target is the OS
 * vault (§15.1/§9.4); for the MVP they live in this file (documented limitation). Inference never
 * reuses the Node Token — only the Application API Key authorizes chat.
 */
import fs from 'node:fs';
import path from 'node:path';
import type { ModelRuntime, PromptInjectionMode, TrustZone } from '@pleiades/contracts';
import { dataDir } from './json-store.js';

/**
 * F16 §5.1 — um servidor com API compatível com OpenAI configurado pelo usuário.
 *
 * NÃO guarda o token: segredos vivem no cofre do main (`providerSecrets.ts`, cifrado com o
 * safeStorage do Electron) e são indexados pelo `id` deste registro. Este arquivo pode ser
 * lido, copiado e versionado sem vazar credencial.
 */
export interface OpenAiProviderConfig {
  id: string;
  label: string;
  /** IP/host e porta vão embutidos aqui (ex.: `https://10.32.0.60:8000`). */
  baseUrl: string;
  /** Custódia DECLARADA pelo usuário. `machine` só é aceita em loopback (F16 §6.2). */
  trustZone: TrustZone;
  enabled: boolean;
  runtime: ModelRuntime;
  /** Certificado fixado (PEM) para CA própria/self-signed — vira CA da conexão (§6.3). */
  tlsCertPem?: string | null;
  /** Fingerprint SHA-256 do certificado fixado, exibido ao usuário para conferência. */
  tlsFingerprint?: string | null;
  /** Suspenso automaticamente quando o certificado muda; exige reconfirmação (§6.3). */
  suspendedReason?: string | null;
  /** Atestação (§6.4): quando a zona vigente foi declarada. */
  declaredAt: string;
  /** Trilha de auditoria das declarações de zona — nunca reescrita, só acrescida. */
  declaredZoneHistory: { zone: TrustZone; at: string }[];
}

export interface HarnessSettings {
  apiUrl?: string;
  nodeToken?: string;
  /** Operator-level token for `GET /models` — distinct from nodeToken/applicationApiKey. */
  adminToken?: string;
  applicationApiKey?: string;
  applicationId?: string;
  nodeId?: string;
  ollamaUrl?: string;
  /**
   * @deprecated F16 — migrado para `openAiProviders` no primeiro boot (ver
   * `migrateLmStudioProvider`). Mantido só para a leitura da migração.
   */
  lmStudioUrl?: string;
  /** @deprecated F16 — o token migra para o cofre cifrado; o campo é apagado na migração. */
  lmStudioApiKey?: string;
  /** F16 — servidores OpenAI-compat configurados pelo usuário. Sem segredos (ver o tipo). */
  openAiProviders?: OpenAiProviderConfig[];
  /** Max seconds to wait for a Pi turn before aborting (UI-editable). */
  piTimeoutSeconds?: number;
  /** F4 — teto de linhas do artefato (tabela) por consulta (UI-editable). */
  analysisRowLimit?: number;
  /** F4 — amostra de linhas retornada ao modelo (UI-editable). */
  analysisSampleLimit?: number;
  /** F4 — timeout, em segundos, de cada consulta SQL (UI-editable). */
  analysisTimeoutSeconds?: number;
  /** F8 — modo global da checagem contra prompt injection (UI-editable). */
  promptInjectionMode?: PromptInjectionMode;
  /**
   * F19 — Workspace ativo. Mora aqui, e não no `store.json`, porque é preferência de sessão
   * de trabalho — "onde eu estava" —, não conteúdo do usuário. Um id inexistente ou
   * arquivado cai para o `Default` no startup, sem erro: é o caminho que um store restaurado
   * de backup percorre.
   */
  activeWorkspaceId?: string;
}

/** F8 — default recomendado: bloquear achados de alto risco. */
export const DEFAULT_PROMPT_INJECTION_MODE: PromptInjectionMode = 'block_high';

const PROMPT_INJECTION_MODES: readonly PromptInjectionMode[] = ['off', 'warn', 'block_high'];

export function isPromptInjectionMode(value: unknown): value is PromptInjectionMode {
  return typeof value === 'string' && (PROMPT_INJECTION_MODES as readonly string[]).includes(value);
}

/** Default Pi turn timeout in seconds, and the allowed range exposed to the UI. */
export const DEFAULT_PI_TIMEOUT_SECONDS = 300;
export const MIN_PI_TIMEOUT_SECONDS = 30;
export const MAX_PI_TIMEOUT_SECONDS = 3600;

/** F4 — defaults e faixas dos limites de análise de dados (§3.2, §8 Fase 3). */
export const DEFAULT_ANALYSIS_ROW_LIMIT = 10_000;
export const MIN_ANALYSIS_ROW_LIMIT = 100;
export const MAX_ANALYSIS_ROW_LIMIT = 100_000;

export const DEFAULT_ANALYSIS_SAMPLE_LIMIT = 200;
export const MIN_ANALYSIS_SAMPLE_LIMIT = 10;
export const MAX_ANALYSIS_SAMPLE_LIMIT = 2_000;

export const DEFAULT_ANALYSIS_TIMEOUT_SECONDS = 30;
export const MIN_ANALYSIS_TIMEOUT_SECONDS = 5;
export const MAX_ANALYSIS_TIMEOUT_SECONDS = 300;

/**
 * `base` permite ao chamador FIXAR a raiz de dados em vez de resolvê-la de novo.
 *
 * `dataDir()` deriva de `$HOME`/env a cada chamada. Quem tem vida longa — o `JsonStore` —
 * resolve a raiz uma vez na construção e a repassa: sem isso, uma troca de `$HOME` no meio
 * da vida faz a instância ler e ESCREVER no `~/.pleiades` real. Foi assim que uma rodada de
 * testes gravou `activeWorkspaceId` no `settings.json` do usuário.
 */
function file(base = dataDir()): string {
  return path.join(base, 'settings.json');
}

export function loadSettings(base = dataDir()): HarnessSettings {
  let onDisk: HarnessSettings = {};
  try {
    onDisk = JSON.parse(fs.readFileSync(file(base), 'utf8')) as HarnessSettings;
  } catch {
    /* first run */
  }
  // Environment overrides (parity with the Python node's env-driven config).
  const envInjection = process.env.PLEIADES_PROMPT_INJECTION_MODE;
  return {
    ...onDisk,
    apiUrl: process.env.PLEIADES_API_URL || onDisk.apiUrl,
    nodeToken: process.env.PLEIADES_NODE_TOKEN || onDisk.nodeToken,
    ollamaUrl: process.env.OLLAMA_URL || onDisk.ollamaUrl || 'http://127.0.0.1:11434',
    lmStudioUrl: process.env.LMSTUDIO_URL || onDisk.lmStudioUrl || 'http://127.0.0.1:1234',
    lmStudioApiKey: process.env.LMSTUDIO_API_KEY || onDisk.lmStudioApiKey,
    promptInjectionMode: isPromptInjectionMode(envInjection) ? envInjection : onDisk.promptInjectionMode,
  };
}

/* ────────────────────────────────────────────────────────────────────────────
 * F16 — registro de provedores OpenAI-compat
 * ──────────────────────────────────────────────────────────────────────────── */

/** Id do provedor herdado da configuração singleton do LM Studio (F16 §5.2). */
export const LMSTUDIO_MIGRATED_PROVIDER_ID = 'lmstudio-migrado';

export function newProviderId(label: string): string {
  const slug = label
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-|-$/g, '')
    .slice(0, 24);
  return `${slug || 'provedor'}-${Math.random().toString(36).slice(2, 8)}`;
}

/**
 * Migração do LM Studio singleton para a lista (F16 §5.2). Idempotente: só roda enquanto
 * `openAiProviders` for `undefined` no disco, e a URL herdada é sempre de loopback, então a
 * zona `machine` é válida e verificada — o comportamento observável não muda.
 *
 * Devolve o token legado para o chamador movê-lo ao cofre cifrado; este módulo nunca grava
 * segredo.
 */
export function migrateLmStudioProvider(
  settings: HarnessSettings,
  now: string,
): { providers: OpenAiProviderConfig[]; legacyApiKey: string | null; migrated: boolean } {
  if (settings.openAiProviders !== undefined) {
    return { providers: settings.openAiProviders, legacyApiKey: null, migrated: false };
  }
  const baseUrl = settings.lmStudioUrl?.trim() || 'http://127.0.0.1:1234';
  const provider: OpenAiProviderConfig = {
    id: LMSTUDIO_MIGRATED_PROVIDER_ID,
    label: 'LM Studio (local)',
    baseUrl,
    trustZone: 'machine',
    enabled: true,
    runtime: 'lm_studio',
    tlsCertPem: null,
    tlsFingerprint: null,
    suspendedReason: null,
    declaredAt: now,
    declaredZoneHistory: [{ zone: 'machine', at: now }],
  };
  return {
    providers: [provider],
    legacyApiKey: settings.lmStudioApiKey?.trim() || null,
    migrated: true,
  };
}

/** Grava a lista e apaga em definitivo os campos singleton do LM Studio. */
export function saveProviders(providers: OpenAiProviderConfig[]): HarnessSettings {
  const next = saveSettings({ openAiProviders: providers });
  if (next.lmStudioUrl !== undefined || next.lmStudioApiKey !== undefined) {
    return deleteSettingsKeys(['lmStudioUrl', 'lmStudioApiKey']);
  }
  return next;
}

/**
 * Insere ou atualiza um provedor, mantendo a trilha de declarações de zona (§6.4).
 *
 * A trilha só é ACRESCIDA — trocar a zona não reescreve o passado, porque é justamente sob a
 * classificação antiga que o conteúdo já enviado foi enviado. Rebaixar zona (ex.: external →
 * institutional) não retroage a sessões existentes (invariante 3 do §6.2).
 */
export function upsertProvider(
  providers: OpenAiProviderConfig[],
  next: OpenAiProviderConfig,
  now: string,
): OpenAiProviderConfig[] {
  const previous = providers.find((p) => p.id === next.id);
  if (!previous) return [...providers, next];
  const zoneChanged = previous.trustZone !== next.trustZone;
  const merged: OpenAiProviderConfig = {
    ...next,
    declaredAt: zoneChanged ? now : previous.declaredAt,
    declaredZoneHistory: zoneChanged
      ? [...previous.declaredZoneHistory, { zone: next.trustZone, at: now }]
      : previous.declaredZoneHistory,
  };
  return providers.map((p) => (p.id === next.id ? merged : p));
}

export function removeProvider(
  providers: OpenAiProviderConfig[],
  id: string,
): OpenAiProviderConfig[] {
  return providers.filter((p) => p.id !== id);
}

/** Remove chaves do arquivo (o spread de `saveSettings` não consegue apagar). */
export function deleteSettingsKeys(keys: (keyof HarnessSettings)[]): HarnessSettings {
  const dir = dataDir();
  fs.mkdirSync(dir, { recursive: true });
  let current: HarnessSettings = {};
  try {
    current = JSON.parse(fs.readFileSync(file(), 'utf8')) as HarnessSettings;
  } catch {
    /* none */
  }
  for (const key of keys) delete current[key];
  fs.writeFileSync(file(), JSON.stringify(current, null, 2), 'utf8');
  return current;
}

export function saveSettings(patch: Partial<HarnessSettings>, base = dataDir()): HarnessSettings {
  fs.mkdirSync(base, { recursive: true });
  let current: HarnessSettings = {};
  try {
    current = JSON.parse(fs.readFileSync(file(base), 'utf8')) as HarnessSettings;
  } catch {
    /* none */
  }
  const next = { ...current, ...patch };
  fs.writeFileSync(file(base), JSON.stringify(next, null, 2), 'utf8');
  return next;
}
