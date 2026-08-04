/**
 * Cofre dos tokens de API dos provedores OpenAI-compat (F16 §6.6).
 *
 * Herda a disciplina de `toolSecrets.ts` — arquivo mode 600 no dir isolado, gravação
 * write-only via IPC (o renderer só enxerga "configurado ✓"), leitura de valores restrita ao
 * main — e acrescenta o que o §6.6 pede: cifragem em repouso com o `safeStorage` do Electron,
 * cuja chave é guardada pelo chaveiro do sistema operacional.
 *
 * Antes da F16 os tokens ficavam em claro em `settings.json`. Com N provedores isso deixava
 * de escalar, e um arquivo mode 600 protege contra outros usuários mas não contra qualquer
 * coisa que rode com a identidade do próprio usuário.
 *
 * Degradação honesta: onde o `safeStorage` não está disponível (tipicamente Linux sem
 * chaveiro), o valor é gravado em claro no arquivo 600 e marcado como `enc: false`, e
 * `encryptionAvailable()` diz a verdade à UI em vez de fingir cifragem.
 */
import { chmodSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { safeStorage } from 'electron';
import { piConfigDir } from './piRuntime';

interface StoredSecret {
  /** Se `value` está cifrado pelo safeStorage (base64) ou em claro (degradação). */
  enc: boolean;
  value: string;
}

type SecretsFile = Record<string, StoredSecret>;

function secretsPath(): string {
  return join(piConfigDir(), 'provider-secrets.json');
}

function readAll(): SecretsFile {
  try {
    const parsed = JSON.parse(readFileSync(secretsPath(), 'utf8')) as unknown;
    if (parsed && typeof parsed === 'object') return parsed as SecretsFile;
  } catch {
    /* ausente ou malformado — começa vazio */
  }
  return {};
}

function writeAll(data: SecretsFile): void {
  mkdirSync(piConfigDir(), { recursive: true });
  writeFileSync(secretsPath(), `${JSON.stringify(data, null, 2)}\n`, { mode: 0o600 });
  try {
    chmodSync(secretsPath(), 0o600);
  } catch {
    /* best-effort em sistemas sem chmod */
  }
}

/** Se a cifragem em repouso está de fato disponível — a UI deve mostrar isso ao usuário. */
export function encryptionAvailable(): boolean {
  try {
    return safeStorage.isEncryptionAvailable();
  } catch {
    return false;
  }
}

/** Grava (string não vazia) ou remove (null/'') o token de um provedor. Não devolve valores. */
export function setProviderSecret(providerId: string, apiKey: string | null): void {
  const data = readAll();
  const trimmed = apiKey?.trim();
  if (!trimmed) {
    delete data[providerId];
    writeAll(data);
    return;
  }
  if (encryptionAvailable()) {
    data[providerId] = { enc: true, value: safeStorage.encryptString(trimmed).toString('base64') };
  } else {
    data[providerId] = { enc: false, value: trimmed };
  }
  writeAll(data);
}

/** Status para a UI — nunca o valor (F16 §6.6). */
export function providerSecretConfigured(providerId: string): boolean {
  return providerId in readAll();
}

export function providerSecretsConfigured(): Record<string, boolean> {
  const out: Record<string, boolean> = {};
  for (const id of Object.keys(readAll())) out[id] = true;
  return out;
}

/**
 * Valor real do token — único ponto de leitura, usado só para montar o header
 * `Authorization` da chamada ao provedor. Nunca deve ir a log, IPC ou disco.
 */
export function getProviderSecret(providerId: string): string | null {
  const entry = readAll()[providerId];
  if (!entry) return null;
  if (!entry.enc) return entry.value;
  try {
    return safeStorage.decryptString(Buffer.from(entry.value, 'base64'));
  } catch {
    // Chave do chaveiro trocada/indisponível: o token é irrecuperável. Falhar em silêncio
    // aqui vira "401 inexplicável" adiante, então é melhor tratar como ausente e deixar a
    // UI pedir a reconfiguração.
    return null;
  }
}

export function deleteProviderSecret(providerId: string): void {
  const data = readAll();
  if (!(providerId in data)) return;
  delete data[providerId];
  writeAll(data);
}
