/**
 * Harness settings + credential storage (node-only). Reads ~/.pleiades/settings.json with env
 * overrides. The Node Token and Application API Key are secrets: the production target is the OS
 * vault (§15.1/§9.4); for the MVP they live in this file (documented limitation). Inference never
 * reuses the Node Token — only the Application API Key authorizes chat.
 */
import fs from 'node:fs';
import path from 'node:path';
import { dataDir } from './json-store.js';

export interface HarnessSettings {
  apiUrl?: string;
  nodeToken?: string;
  applicationApiKey?: string;
  applicationId?: string;
  nodeId?: string;
  ollamaUrl?: string;
  /** Max seconds to wait for a Pi turn before aborting (UI-editable). */
  piTimeoutSeconds?: number;
}

/** Default Pi turn timeout in seconds, and the allowed range exposed to the UI. */
export const DEFAULT_PI_TIMEOUT_SECONDS = 300;
export const MIN_PI_TIMEOUT_SECONDS = 30;
export const MAX_PI_TIMEOUT_SECONDS = 3600;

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
  return {
    ...onDisk,
    apiUrl: process.env.PLEIADES_API_URL || onDisk.apiUrl,
    nodeToken: process.env.PLEIADES_NODE_TOKEN || onDisk.nodeToken,
    ollamaUrl: process.env.OLLAMA_URL || onDisk.ollamaUrl || 'http://127.0.0.1:11434',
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
