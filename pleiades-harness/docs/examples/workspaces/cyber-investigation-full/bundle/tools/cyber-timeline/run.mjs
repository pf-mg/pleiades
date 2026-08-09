import { readFileSync, realpathSync, statSync } from 'node:fs';
import { extname, isAbsolute, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const TS = /\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:?\d{2})?\b/;

function inside(root, value) {
  if (!value || isAbsolute(value)) throw new Error('Informe um caminho relativo ao workspace.');
  const realRoot = realpathSync(root);
  const target = realpathSync(resolve(realRoot, value));
  const rel = relative(realRoot, target);
  if (!rel || rel.startsWith('..') || isAbsolute(rel) || !statSync(target).isFile()) throw new Error('Arquivo fora do workspace ou inválido.');
  return { target, rel };
}

function rows(text, extension) {
  if (extension === '.json') { const value = JSON.parse(text); return Array.isArray(value) ? value : [value]; }
  if (extension === '.jsonl' || extension === '.ndjson') return text.split(/\r?\n/).filter(Boolean).map((line) => JSON.parse(line));
  if (extension === '.csv') {
    const lines = text.split(/\r?\n/).filter(Boolean);
    const headers = (lines.shift() ?? '').split(',').map((v) => v.trim());
    return lines.map((line) => Object.fromEntries(line.split(',').map((value, index) => [headers[index] || `field_${index}`, value.trim()])));
  }
  return text.split(/\r?\n/).filter(Boolean).map((line) => ({ message: line }));
}

export function build(payload) {
  const args = payload.arguments ?? {};
  const { target, rel } = inside(payload.workspace_root, args.arquivo);
  const text = readFileSync(target, 'utf8');
  if (text.length > 50 * 1024 * 1024) throw new Error('Fonte acima do limite de 50 MB.');
  const events = [];
  let missing = 0;
  for (const [index, row] of rows(text, extname(target).toLowerCase()).entries()) {
    const object = row && typeof row === 'object' ? row : { value: row };
    const preferred = ['timestamp', '@timestamp', 'time', 'datetime', 'date', 'created_at'].map((key) => object[key]).find((value) => typeof value === 'string');
    const raw = preferred || JSON.stringify(object).match(TS)?.[0];
    if (!raw) { missing += 1; continue; }
    const normalized = raw.includes(' ') ? raw.replace(' ', 'T') : raw;
    const epoch = Date.parse(normalized);
    events.push({ timestamp_observed: raw, timestamp_iso: Number.isNaN(epoch) ? null : new Date(epoch).toISOString(), source: rel, source_row: index + 1, event: object });
  }
  events.sort((a, b) => (a.timestamp_iso ?? a.timestamp_observed).localeCompare(b.timestamp_iso ?? b.timestamp_observed) || a.source_row - b.source_row);
  return {
    model_text: `Timeline de ${rel}: ${events.length} evento(s) com timestamp, ${missing} linha(s) sem timestamp omitida(s). Valores sem offset não receberam timezone inventado${args.timezone_default ? `; rótulo informado: ${args.timezone_default}` : ''}.`,
    artifact: { source: rel, timezone_default: args.timezone_default ?? null, omitted_without_timestamp: missing, events },
  };
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try { process.stdout.write(JSON.stringify(build(JSON.parse(readFileSync(0, 'utf8'))))); }
  catch (error) { process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`); process.exit(1); }
}
