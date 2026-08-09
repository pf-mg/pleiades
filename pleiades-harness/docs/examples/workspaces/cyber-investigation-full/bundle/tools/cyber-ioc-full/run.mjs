import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export const refang = (value) => String(value ?? '').replace(/hxxps/gi, 'https').replace(/hxxp/gi, 'http').replace(/\[(?:\.|dot)\]|\((?:\.|dot)\)/gi, '.').replace(/\[(?:@|at)\]|\((?:@|at)\)/gi, '@');
export const defang = (value) => refang(value).replace(/https/gi, 'hxxps').replace(/http/gi, 'hxxp').replace(/@/g, '[@]').replace(/\./g, '[.]');
const validIp = (value) => value.split('.').length === 4 && value.split('.').every((part) => /^\d{1,3}$/.test(part) && Number(part) <= 255);

export function extract(text) {
  const source = refang(text);
  const out = [];
  const seen = new Set();
  const add = (type, value) => { const key = `${type}:${value.toLowerCase()}`; if (!seen.has(key)) { seen.add(key); out.push({ type, value, defanged: defang(value) }); } };
  for (const [type, regex] of [['sha256', /\b[a-f0-9]{64}\b/gi], ['sha1', /\b[a-f0-9]{40}\b/gi], ['md5', /\b[a-f0-9]{32}\b/gi]]) for (const match of source.matchAll(regex)) add(type, match[0].toLowerCase());
  for (const match of source.matchAll(/https?:\/\/[^\s<>"']+/gi)) { const raw = match[0].replace(/[),.;]+$/, ''); try { const url = new URL(raw); url.hostname = url.hostname.toLowerCase(); add('url', url.toString()); } catch {} }
  for (const match of source.matchAll(/\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,63}\b/gi)) add('email', match[0].toLowerCase());
  for (const match of source.matchAll(/\b(?:\d{1,3}\.){3}\d{1,3}\b/g)) if (validIp(match[0])) add('ipv4', match[0]);
  for (const match of source.matchAll(/\b(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}\b/gi)) add('domain', match[0].toLowerCase());
  return out;
}

export function execute(args) {
  const text = String(args.text ?? '');
  if (!text || text.length > 1_000_000) throw new Error('Texto vazio ou acima de 1.000.000 caracteres.');
  if (args.operation === 'defang' || args.operation === 'refang') { const value = args.operation === 'defang' ? defang(text) : refang(text); return { model_text: value, artifact: { operation: args.operation, value } }; }
  if (args.operation !== 'extract') throw new Error('Operação inválida.');
  const iocs = extract(text);
  return { model_text: `Extração offline: ${iocs.length} IOC(s) único(s). Nenhuma consulta externa foi realizada.\n${iocs.slice(0, 100).map((ioc) => `- ${ioc.type}: ${ioc.defanged}`).join('\n')}`, artifact: { iocs } };
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try { const payload = JSON.parse(readFileSync(0, 'utf8')); process.stdout.write(JSON.stringify(execute(payload.arguments ?? {}))); }
  catch (error) { process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`); process.exit(1); }
}
