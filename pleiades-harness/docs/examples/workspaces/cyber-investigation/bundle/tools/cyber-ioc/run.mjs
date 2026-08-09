/** Operações locais e determinísticas sobre indicadores cibernéticos. */
import { readSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const MAX_TEXT = 1_000_000;

export function refang(text) {
  return String(text ?? '')
    .replace(/hxxps/gi, 'https')
    .replace(/hxxp/gi, 'http')
    .replace(/\[(?:\.|dot)\]|\((?:\.|dot)\)/gi, '.')
    .replace(/\[(?:@|at)\]|\((?:@|at)\)/gi, '@');
}

export function defang(text) {
  return refang(text)
    .replace(/https/gi, 'hxxps')
    .replace(/http/gi, 'hxxp')
    .replace(/@/g, '[@]')
    .replace(/\./g, '[.]');
}

function validIpv4(value) {
  const parts = value.split('.');
  return parts.length === 4 && parts.every((part) => /^\d{1,3}$/.test(part) && Number(part) <= 255);
}

function normalizeUrl(value) {
  try {
    const parsed = new URL(value);
    if (!['http:', 'https:'].includes(parsed.protocol)) return null;
    parsed.hostname = parsed.hostname.toLowerCase();
    return parsed.toString();
  } catch {
    return null;
  }
}

function add(found, seen, type, value, observed = value) {
  const key = `${type}\0${value.toLowerCase()}`;
  if (seen.has(key)) return;
  seen.add(key);
  found.push({ type, value, observed, defanged: defang(value) });
}

export function extractIocs(input) {
  const original = String(input ?? '');
  const text = refang(original);
  const found = [];
  const seen = new Set();

  for (const match of text.matchAll(/\b[a-fA-F0-9]{64}\b/g)) add(found, seen, 'sha256', match[0].toLowerCase());
  for (const match of text.matchAll(/\b[a-fA-F0-9]{40}\b/g)) add(found, seen, 'sha1', match[0].toLowerCase());
  for (const match of text.matchAll(/\b[a-fA-F0-9]{32}\b/g)) add(found, seen, 'md5', match[0].toLowerCase());

  const urls = [];
  for (const match of text.matchAll(/https?:\/\/[^\s<>"']+/gi)) {
    const observed = match[0].replace(/[),.;]+$/, '');
    const normalized = normalizeUrl(observed);
    if (!normalized) continue;
    urls.push(normalized);
    add(found, seen, 'url', normalized, observed);
  }

  const emailDomains = new Set();
  for (const match of text.matchAll(/\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,63}\b/gi)) {
    const email = match[0].toLowerCase();
    emailDomains.add(email.split('@')[1]);
    add(found, seen, 'email', email);
  }

  for (const match of text.matchAll(/\b(?:\d{1,3}\.){3}\d{1,3}\b/g)) {
    if (validIpv4(match[0])) add(found, seen, 'ipv4', match[0]);
  }

  const urlHosts = new Set(urls.map((value) => new URL(value).hostname));
  for (const match of text.matchAll(/\b(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}\b/gi)) {
    const domain = match[0].toLowerCase();
    if (urlHosts.has(domain) || emailDomains.has(domain)) continue;
    add(found, seen, 'domain', domain);
  }

  const order = ['ipv4', 'domain', 'url', 'email', 'md5', 'sha1', 'sha256'];
  return found.sort((a, b) => order.indexOf(a.type) - order.indexOf(b.type) || a.value.localeCompare(b.value));
}

export function execute(arguments_) {
  const operation = arguments_?.operation;
  const text = String(arguments_?.text ?? '');
  if (!['extract', 'defang', 'refang'].includes(operation)) throw new Error('Operação inválida.');
  if (!text) throw new Error('Informe o texto a processar.');
  if (text.length > MAX_TEXT) throw new Error(`O texto excede o limite de ${MAX_TEXT} caracteres.`);

  if (operation === 'defang') {
    const value = defang(text);
    return { model_text: value, operation, value };
  }
  if (operation === 'refang') {
    const value = refang(text);
    return { model_text: value, operation, value };
  }

  const iocs = extractIocs(text);
  const counts = Object.fromEntries([...new Set(iocs.map((ioc) => ioc.type))].map((type) => [type, iocs.filter((ioc) => ioc.type === type).length]));
  const lines = iocs.slice(0, 100).map((ioc) => `- ${ioc.type}: ${ioc.value}`);
  const model_text = [
    `Extração local: ${iocs.length} indicador(es) único(s). Nenhuma consulta externa foi realizada.`,
    ...lines,
    ...(iocs.length > 100 ? [`… e mais ${iocs.length - 100} indicador(es).`] : []),
  ].join('\n');
  return { model_text, operation, counts, iocs };
}

function readStdin() {
  const chunks = [];
  const buffer = Buffer.alloc(65_536);
  for (;;) {
    let size;
    try {
      size = readSync(0, buffer, 0, buffer.length, null);
    } catch (error) {
      if (error.code === 'EAGAIN') continue;
      break;
    }
    if (size <= 0) break;
    chunks.push(Buffer.from(buffer.subarray(0, size)));
  }
  return Buffer.concat(chunks).toString('utf8');
}

function main() {
  try {
    const payload = JSON.parse(readStdin());
    process.stdout.write(JSON.stringify(execute(payload.arguments ?? {})));
  } catch (error) {
    process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`);
    process.exit(1);
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main();
