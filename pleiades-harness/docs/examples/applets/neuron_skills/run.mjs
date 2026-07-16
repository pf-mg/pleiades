/**
 * Neuron Skills — face tool `neuron_sync` (protocolo subprocess do harness, F7 §2).
 *
 * Entrada (stdin): {"arguments": {"pasta_eml": "eml", "destino": "neuron-skills"}, "workspace_root": "..."}
 * Saída (stdout): JSON {listed, synced, failed, skipped, total}. Logs em stderr.
 *
 * Fase 0 da F15 (docs/feature-f15-applet-neuron-skills.md): importa .eml exportados do
 * Gmail de uma pasta do workspace — sem rede, sem OAuth. O parser é um porte simplificado
 * de neuron_skills/parser.py (projeto Python original); calibre com e-mails reais.
 * Node puro, sem dependências.
 */

import { readdirSync, readFileSync, writeFileSync, mkdirSync, existsSync } from 'node:fs';
import { join, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

// node:sqlite (import do skills.db) é carregado sob demanda — o modo .eml continua
// funcionando em Node sem o módulo.
const require = createRequire(import.meta.url);

/* ── Decodificação MIME ──────────────────────────────────────────────────── */

function decodeQuotedPrintable(text) {
  return text
    .replace(/=\r?\n/g, '')
    .replace(/=([0-9A-Fa-f]{2})/g, (_, h) => String.fromCharCode(parseInt(h, 16)));
}

/** quoted-printable produz bytes como chars 0–255; reinterpreta como UTF-8. */
function latin1ToUtf8(text) {
  return Buffer.from(text, 'latin1').toString('utf8');
}

/** RFC 2047: assuntos como "=?UTF-8?B?8J+YuA==?= Cursor..." */
function decodeEncodedWords(value) {
  return value
    .replace(/=\?([^?]+)\?([BbQq])\?([^?]*)\?=/g, (_, charset, enc, data) => {
      const cs = /utf-?8/i.test(charset) ? 'utf8' : 'latin1';
      if (enc.toUpperCase() === 'B') return Buffer.from(data, 'base64').toString(cs);
      const bytes = decodeQuotedPrintable(data.replace(/_/g, ' '));
      return Buffer.from(bytes, 'latin1').toString(cs);
    })
    .replace(/\?=\s+=\?/g, '?==?');
}

function parseHeaders(headerBlock) {
  const headers = {};
  const lines = headerBlock.split(/\r?\n/);
  let current = null;
  for (const line of lines) {
    if (/^[ \t]/.test(line) && current) {
      headers[current] += ' ' + line.trim();
    } else {
      const m = line.match(/^([\w-]+):\s*(.*)$/);
      if (m) {
        current = m[1].toLowerCase();
        headers[current] = m[2];
      }
    }
  }
  return headers;
}

function decodeBody(body, encoding, charset) {
  const enc = (encoding || '').toLowerCase().trim();
  const cs = /utf-?8/i.test(charset || 'utf-8') ? 'utf8' : 'latin1';
  if (enc === 'base64') return Buffer.from(body.replace(/\s+/g, ''), 'base64').toString(cs);
  if (enc === 'quoted-printable') {
    const decoded = decodeQuotedPrintable(body);
    return cs === 'utf8' ? latin1ToUtf8(decoded) : decoded;
  }
  return body;
}

/** Percorre o MIME (multipart recursivo) e devolve a maior parte text/html. */
function extractHtmlParts(raw) {
  const sepIdx = raw.search(/\r?\n\r?\n/);
  if (sepIdx < 0) return [];
  const headers = parseHeaders(raw.slice(0, sepIdx));
  const body = raw.slice(sepIdx).replace(/^\r?\n\r?\n/, '');
  const ctype = headers['content-type'] || 'text/plain';

  const boundaryMatch = ctype.match(/boundary\s*=\s*"?([^";]+)"?/i);
  if (/^multipart\//i.test(ctype) && boundaryMatch) {
    const boundary = boundaryMatch[1];
    const parts = body.split(new RegExp(`\\r?\\n--${boundary.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?:--)?\\r?\\n?`));
    const found = [];
    for (const part of parts) {
      if (part.trim()) found.push(...extractHtmlParts(part));
    }
    return found;
  }

  if (/^text\/html/i.test(ctype)) {
    const charset = (ctype.match(/charset\s*=\s*"?([^";]+)"?/i) || [])[1];
    return [decodeBody(body, headers['content-transfer-encoding'], charset)];
  }
  return [];
}

export function parseEml(raw) {
  const sepIdx = raw.search(/\r?\n\r?\n/);
  const headers = parseHeaders(sepIdx > 0 ? raw.slice(0, sepIdx) : raw);
  const subject = decodeEncodedWords(headers['subject'] || '').trim();
  let receivedAt = null;
  if (headers['date']) {
    const d = new Date(headers['date']);
    if (!Number.isNaN(d.getTime())) receivedAt = d;
  }
  const htmls = extractHtmlParts(raw);
  const html = htmls.length ? htmls.reduce((a, b) => (b.length > a.length ? b : a)) : null;
  return { subject, receivedAt, html };
}

/* ── HTML → texto ────────────────────────────────────────────────────────── */

const ENTITIES = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ', rsquo: '’', lsquo: '‘', rdquo: '”', ldquo: '“', mdash: '—', ndash: '–', hellip: '…' };

function decodeEntities(text) {
  return text
    .replace(/&#x([0-9a-fA-F]+);/g, (_, h) => String.fromCodePoint(parseInt(h, 16)))
    .replace(/&#(\d+);/g, (_, d) => String.fromCodePoint(parseInt(d, 10)))
    .replace(/&([a-zA-Z]+);/g, (_, name) => ENTITIES[name] ?? `&${name};`);
}

function stripInvisible(html) {
  return html
    .replace(/<!--[\s\S]*?-->/g, '')
    .replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, '')
    .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, '')
    .replace(/<head\b[^>]*>[\s\S]*?<\/head>/gi, '');
}

/** Quebra o HTML em linhas de texto (uma por bloco), preservando a ordem. */
function htmlToLines(html) {
  const withBreaks = stripInvisible(html)
    .replace(/<\/(p|h[1-6]|td|div|li|tr|table|blockquote|pre)>/gi, '\n')
    .replace(/<br\s*\/?>/gi, '\n');
  const text = decodeEntities(withBreaks.replace(/<[^>]+>/g, ' '));
  return text
    .split('\n')
    .map((l) => l.replace(/[​‌﻿]/g, '').replace(/\s+/g, ' ').trim())
    .filter((l) => l.length > 0);
}

/* ── Parser da seção "AI Skill of the Day" (porte de parser.py) ──────────── */

const END_MARKERS = ['advertisement', 'sponsor', 'unsubscribe', 'view in browser', 'read online', 'share this', 'refer a friend'];
const TITLE_SUFFIX = /(?:ai skill of the day|prompt tip of the day)\s*[:\-–—]?\s*(.*)$/i;

function isStrongHeader(line) {
  if (line.length > 120) return false;
  const t = line.toLowerCase();
  return t.includes('ai skill of the day') || t.includes('prompt tip of the day');
}

function isSectionHeader(line) {
  if (line.length > 120) return false;
  if (isStrongHeader(line)) return true;
  const t = line.toLowerCase();
  if (t.includes('ai skill') && t.includes('day')) return true;
  if (line.includes('\u{1f393}') && (t.includes('skill') || line.startsWith('\u{1f393}'))) return true;
  return false;
}

/**
 * Início da seção: prioriza o marcador forte ("AI Skill of the Day") — o sumário do
 * topo do e-mail costuma ter uma linha 🎓 que engana a heurística fraca. O formato
 * mais novo da newsletter usa direto "🎓 <título>", coberto pelo fallback.
 */
function findSectionStart(lines) {
  const strong = lines.findIndex(isStrongHeader);
  if (strong >= 0) return strong;
  return lines.findIndex((l) => l.startsWith('\u{1f393}') && l.length > 8 && l.length <= 160);
}

function isEndMarker(line) {
  const t = line.toLowerCase().trim();
  if (t.length < 4) return false;
  return END_MARKERS.some((m) => t.includes(m));
}

function titleFromHeader(line) {
  const m = line.match(TITLE_SUFFIX);
  if (m && m[1] && m[1].trim().length > 3) return m[1].trim().replace(/^[:\-–—\s]+/, '');
  // Formato novo: "🎓 <título>" sem o marcador textual (como no parser.py).
  if (line.startsWith('\u{1f393}')) {
    const rest = line.replace(/^\u{1f393}️?/u, '').replace(/^[:\-–—\s]+/, '').trim();
    if (rest.length > 3 && !/^ai skill( of the day)?$/i.test(rest)) return rest;
  }
  return null;
}

/** Maior bloco <pre>/<code>/<blockquote> dentro do trecho HTML da seção. */
function extractPrompt(htmlSlice) {
  const candidates = [];
  const re = /<(pre|code|blockquote)\b[^>]*>([\s\S]*?)<\/\1>/gi;
  let m;
  while ((m = re.exec(htmlSlice)) !== null) {
    const text = decodeEntities(
      m[2].replace(/<br\s*\/?>/gi, '\n').replace(/<\/p>/gi, '\n').replace(/<[^>]+>/g, ''),
    )
      .split('\n')
      .map((l) => l.replace(/\s+/g, ' ').trim())
      .join('\n')
      .trim();
    if (text.length > 8) candidates.push(text);
  }
  if (!candidates.length) return '';
  return candidates.reduce((a, b) => (b.length > a.length ? b : a));
}

function firstLink(htmlSlice) {
  const m = htmlSlice.match(/<a\b[^>]*href\s*=\s*"(https?:\/\/[^"]+)"/i);
  return m ? decodeEntities(m[1]) : null;
}

const JUNK_LINE = /the neuron|read online|view in browser|advertise with us|together with|presented by/i;

/** Textos de h1–h4/strong/b do trecho da seção — é onde o título de verdade mora. */
function extractHeadings(htmlSlice) {
  const out = [];
  const re = /<(h[1-4]|strong|b)\b[^>]*>([\s\S]*?)<\/\1>/gi;
  let m;
  while ((m = re.exec(htmlSlice)) !== null) {
    const text = decodeEntities(m[2].replace(/<[^>]+>/g, ' ')).replace(/\s+/g, ' ').trim();
    if (text) out.push(text);
  }
  return out;
}

function usableTitle(text) {
  return text.length >= 4 && text.length <= 120 && !isSectionHeader(text) && !JUNK_LINE.test(text);
}

export function parseSkillHtml(html) {
  const failed = (error) => ({
    title: '', summary: '', body_text: '', prompt_text: '', source_url: null,
    parse_status: 'failed', parse_error: error,
  });
  if (!html || !html.trim()) return failed('HTML vazio');

  const lines = htmlToLines(html);
  const startIdx = findSectionStart(lines);
  if (startIdx < 0) return failed('Seção "AI Skill of the Day" não encontrada');

  const collected = [];
  for (let i = startIdx + 1; i < lines.length && collected.length < 80; i++) {
    const line = lines[i];
    if (isEndMarker(line)) break;
    if (isSectionHeader(line) && collected.length) break;
    collected.push(line);
  }

  // Trecho HTML da seção (para título, prompt e link): do marcador ao 1º end marker.
  const clean = stripInvisible(html);
  const markerRe = /ai\s+skill\s+of\s+the\s+day|prompt\s+tip\s+of\s+the\s+day/i;
  let startPos = clean.search(markerRe);
  // Formato novo sem marcador textual: procura o 🎓 do cabeçalho da seção.
  if (startPos < 0) startPos = clean.search(/\u{1f393}|&#127891;|&#x1f393;/iu);
  let htmlSlice = startPos >= 0 ? clean.slice(startPos) : clean;
  for (const marker of END_MARKERS) {
    const idx = htmlSlice.toLowerCase().indexOf(marker, 200);
    if (idx > 0) htmlSlice = htmlSlice.slice(0, idx);
  }

  // Título: cabeçalho combinado ("AI Skill of the Day: X") > primeiro heading usável
  // do trecho (h1–h4/strong/b, como no parser.py) > primeira linha plausível.
  const headings = extractHeadings(htmlSlice);
  let title = titleFromHeader(lines[startIdx]);
  if (!title) title = headings.map(titleFromHeader).find(Boolean) ?? null;
  if (!title) title = headings.find(usableTitle) ?? null;
  if (!title) title = collected.slice(0, 10).find(usableTitle) ?? null;
  title = title || 'AI Skill (sem título)';

  const bodyText = collected.join('\n\n');
  const titleIdx = collected.findIndex((l) => l.includes(title));
  const summary =
    collected
      .slice(titleIdx >= 0 ? titleIdx + 1 : 0)
      .find((l) => l.length > 40 && !l.includes(title) && !JUNK_LINE.test(l))
      ?.slice(0, 500) ?? '';

  const promptText = extractPrompt(htmlSlice);
  const sourceUrl = firstLink(htmlSlice);

  if (!promptText && !bodyText) return failed('Nenhum conteúdo extraído da seção');
  return {
    title, summary, body_text: bodyText, prompt_text: promptText,
    source_url: sourceUrl, parse_status: 'ok', parse_error: null,
  };
}

/* ── Acervo no workspace ─────────────────────────────────────────────────── */

const PARSE_VERSION = 1;

function slugify(text) {
  return text
    .toLowerCase()
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 60) || 'sem-titulo';
}

function insideRoot(root, target) {
  const r = resolve(root);
  const t = resolve(target);
  return t === r || t.startsWith(r + sep);
}

/** Item normalizado de qualquer fonte, pronto para o upsert no acervo. */
function itemFromEml(dir, file) {
  const messageId = `eml:${file.replace(/\.eml$/i, '')}`;
  const eml = parseEml(readFileSync(join(dir, file), 'utf8'));
  if (!eml.html) return { messageId, skipped: true };
  const parsed = parseSkillHtml(eml.html);
  if (parsed.parse_status === 'failed' && eml.subject) parsed.title = eml.subject;
  return {
    messageId,
    subject: eml.subject,
    receivedAt: eml.receivedAt,
    parsed,
    pt: {},
    source: 'eml',
  };
}

/**
 * Importa o acervo completo de um skills.db do neuron-skills-browser (a implementação
 * de referência em Python) — inclusive as traduções PT-BR já geradas lá.
 */
function itemsFromSqlite(dbPath) {
  let DatabaseSync;
  try {
    ({ DatabaseSync } = require('node:sqlite'));
  } catch {
    throw new Error('Importar skills.db requer Node 22.5+ (módulo node:sqlite indisponível).');
  }
  const db = new DatabaseSync(dbPath, { readOnly: true });
  try {
    const rows = db.prepare(
      'SELECT gmail_message_id, received_at, title, summary, body_text, prompt_text, ' +
      'source_url, parse_status, parse_error, title_pt, summary_pt, body_text_pt, ' +
      'prompt_text_pt, translated_at, imported_to_leia_at FROM skills ORDER BY received_at',
    ).all();
    return rows.map((r) => ({
      messageId: `gmail:${r.gmail_message_id}`,
      subject: r.title || '',
      receivedAt: r.received_at ? new Date(r.received_at) : null,
      parsed: {
        title: r.title || 'AI Skill (sem título)',
        summary: r.summary || '',
        body_text: r.body_text || '',
        prompt_text: r.prompt_text || '',
        source_url: r.source_url || null,
        parse_status: r.parse_status === 'ok' ? 'ok' : 'failed',
        parse_error: r.parse_error || null,
      },
      pt: {
        title_pt: r.title_pt || '',
        summary_pt: r.summary_pt || '',
        body_text_pt: r.body_text_pt || '',
        prompt_text_pt: r.prompt_text_pt || '',
        translated_at: r.translated_at || null,
        imported_at: r.imported_to_leia_at || null,
      },
    }));
  } finally {
    db.close();
  }
}

function main() {
  const payload = JSON.parse(readFileSync(0, 'utf8'));
  const args = payload.arguments || {};
  const root = payload.workspace_root;
  if (!root) throw new Error('workspace_root ausente no payload');
  if (!args.pasta_eml && !args.banco_sqlite) {
    throw new Error('Informe pasta_eml (pasta de .eml) ou banco_sqlite (skills.db).');
  }

  const destDir = resolve(root, args.destino || 'neuron-skills');
  // O harness já valida path_arguments; revalidação defensiva (fail closed).
  if (!insideRoot(root, destDir)) throw new Error('Caminho fora do workspace bloqueado');

  const skillsDir = join(destDir, 'skills');
  mkdirSync(skillsDir, { recursive: true });

  const indexPath = join(destDir, 'index.json');
  let index = { parse_version: PARSE_VERSION, updated_at: null, skills: [] };
  if (existsSync(indexPath)) {
    try { index = JSON.parse(readFileSync(indexPath, 'utf8')); } catch { /* recomeça */ }
  }
  const byMessageId = new Map((index.skills || []).map((s) => [s.gmail_message_id, s]));
  const usedFiles = new Set([...byMessageId.values()].map((s) => s.file));

  let listed = 0, synced = 0, failed = 0, skipped = 0;

  const dupKey = (dateIso, title) => `${(dateIso || '').slice(0, 10)}|${(title || '').toLowerCase().trim()}`;
  const knownKeys = new Set([...byMessageId.values()].map((s) => dupKey(s.received_at, s.title)));

  const upsert = (item) => {
    listed++;
    if (item.skipped) { skipped++; return; }
    const { messageId, subject, receivedAt, parsed, pt } = item;

    const dateStr = (receivedAt ?? new Date()).toISOString().slice(0, 10);
    // Mesmo e-mail via fontes diferentes (skills.db usa id do Gmail; .eml usa o nome
    // do arquivo): dedupe por data+título — o .eml não duplica o que o banco já trouxe.
    if (item.source === 'eml' && !byMessageId.has(messageId) && knownKeys.has(dupKey(dateStr, parsed.title))) {
      skipped++;
      return;
    }
    let fileName = byMessageId.get(messageId)?.file;
    if (!fileName) {
      const base = `${dateStr}-${slugify(parsed.title)}`;
      fileName = `${base}.json`;
      for (let n = 2; usedFiles.has(fileName); n++) fileName = `${base}-${n}.json`;
    }
    usedFiles.add(fileName);

    const record = {
      skill_id: fileName.replace(/\.json$/, ''),
      gmail_message_id: messageId,
      received_at: (receivedAt ?? new Date()).toISOString(),
      subject,
      ...parsed,
      parse_version: PARSE_VERSION,
      title_pt: pt.title_pt || '', summary_pt: pt.summary_pt || '',
      body_text_pt: pt.body_text_pt || '', prompt_text_pt: pt.prompt_text_pt || '',
      translated_at: pt.translated_at || null,
      imported_template_id: null, imported_at: pt.imported_at || null,
    };
    // Upsert preserva traduções/exportações já feitas no acervo (ex.: via applet).
    const skillPath = join(skillsDir, fileName);
    if (existsSync(skillPath)) {
      try {
        const prev = JSON.parse(readFileSync(skillPath, 'utf8'));
        for (const k of ['title_pt', 'summary_pt', 'body_text_pt', 'prompt_text_pt', 'translated_at', 'imported_template_id', 'imported_at']) {
          if (prev[k]) record[k] = prev[k];
        }
      } catch { /* regrava */ }
    }
    writeFileSync(skillPath, JSON.stringify(record, null, 2) + '\n', 'utf8');
    byMessageId.set(messageId, {
      gmail_message_id: messageId,
      file: fileName,
      received_at: record.received_at,
      title: record.title,
      parse_status: record.parse_status,
    });
    knownKeys.add(dupKey(record.received_at, record.title));
    if (record.parse_status === 'ok') synced++; else failed++;
    if (listed % 50 === 0) process.stderr.write(`[neuron_sync] … ${listed} processados\n`);
  };

  if (args.banco_sqlite) {
    const dbPath = resolve(root, args.banco_sqlite);
    if (!insideRoot(root, dbPath)) throw new Error('Caminho fora do workspace bloqueado');
    if (!existsSync(dbPath)) throw new Error(`Banco não encontrado no workspace: ${args.banco_sqlite}`);
    process.stderr.write(`[neuron_sync] importando acervo de ${args.banco_sqlite}\n`);
    for (const item of itemsFromSqlite(dbPath)) upsert(item);
  }

  if (args.pasta_eml) {
    const emlDir = resolve(root, args.pasta_eml);
    if (!insideRoot(root, emlDir)) throw new Error('Caminho fora do workspace bloqueado');
    if (!existsSync(emlDir)) throw new Error(`Pasta não encontrada no workspace: ${args.pasta_eml}`);
    const files = readdirSync(emlDir).filter((f) => f.toLowerCase().endsWith('.eml')).sort();
    for (const file of files) {
      process.stderr.write(`[neuron_sync] processando ${file}\n`);
      try {
        upsert(itemFromEml(emlDir, file));
      } catch (err) {
        process.stderr.write(`[neuron_sync]   ERRO: ${err.message}\n`);
        listed++;
        failed++;
      }
    }
  }

  index.parse_version = PARSE_VERSION;
  index.updated_at = new Date().toISOString();
  index.skills = [...byMessageId.values()].sort((a, b) => (a.received_at < b.received_at ? 1 : -1));
  writeFileSync(indexPath, JSON.stringify(index, null, 2) + '\n', 'utf8');

  process.stdout.write(JSON.stringify({ listed, synced, failed, skipped, total: index.skills.length }));
}

// Executa só quando chamado como script (o harness roda `node run.mjs`); importável
// em testes/depuração sem efeitos colaterais.
if (process.argv[1] && fileURLToPath(import.meta.url) === resolve(process.argv[1])) {
  try {
    main();
  } catch (err) {
    process.stderr.write(`[neuron_sync] fatal: ${err.message}\n`);
    process.exit(1);
  }
}
