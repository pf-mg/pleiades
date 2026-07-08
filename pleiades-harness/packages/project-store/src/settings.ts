/**
 * Harness settings + credential storage (node-only). Reads ~/.pleiades/settings.json with env
 * overrides. The Node Token and Application API Key are secrets: the production target is the OS
 * vault (§15.1/§9.4); for the MVP they live in this file (documented limitation). Inference never
 * reuses the Node Token — only the Application API Key authorizes chat.
 */
import fs from 'node:fs';
import path from 'node:path';
import type { PromptInjectionMode } from '@pleiades/contracts';
import { dataDir } from './json-store.js';

export interface HarnessSettings {
  apiUrl?: string;
  nodeToken?: string;
  /** Operator-level token for `GET /models` — distinct from nodeToken/applicationApiKey. */
  adminToken?: string;
  applicationApiKey?: string;
  applicationId?: string;
  nodeId?: string;
  ollamaUrl?: string;
  /** LM Studio (runtime local, API OpenAI-compat) — URL base do servidor. */
  lmStudioUrl?: string;
  /** LM Studio — token de API opcional (o servidor pode exigir autenticação). Segredo: mesmo MVP dos demais. */
  lmStudioApiKey?: string;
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

function file(): string {
  return path.join(dataDir(), 'settings.json');
}

export function loadSettings(): HarnessSettings {
  let onDisk: HarnessSettings = {};
  try {
    onDisk = JSON.parse(fs.readFileSync(file(), 'utf8')) as HarnessSettings;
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

export function saveSettings(patch: Partial<HarnessSettings>): HarnessSettings {
  const dir = dataDir();
  fs.mkdirSync(dir, { recursive: true });
  let current: HarnessSettings = {};
  try {
    current = JSON.parse(fs.readFileSync(file(), 'utf8')) as HarnessSettings;
  } catch {
    /* none */
  }
  const next = { ...current, ...patch };
  fs.writeFileSync(file(), JSON.stringify(next, null, 2), 'utf8');
  return next;
}
