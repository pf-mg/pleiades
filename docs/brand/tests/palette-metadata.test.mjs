// Feature: pleiades-visual-identity, Property 2: Every palette color has complete metadata
// **Validates: Requirements 4.2**
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const HTML_PATH = join(dirname(fileURLToPath(import.meta.url)), '..', 'pleiades-brand-guide.html');
const ITERATIONS = 100;
const HEX_RE = /^#[0-9A-F]{6}$/;

// ---------- helpers ----------
function parseAttrs(tag) {
  const attrs = {};
  const re = /([\w:-]+)(?:\s*=\s*"([^"]*)")?/g;
  let m;
  const body = tag.replace(/^<\w+/, '').replace(/\/?>$/, '');
  while ((m = re.exec(body))) attrs[m[1]] = m[2] ?? '';
  return attrs;
}

const stripTags = (s) => s.replace(/<[^>]*>/g, '');

// Returns rows { attrs, th, firstTd, swatch, hexText, copyBtn } from table#color-table.
function parsePaletteRows(html) {
  const t = html.match(/<table[^>]*id="color-table"[^>]*>([\s\S]*?)<\/table>/);
  if (!t) return [];
  const rows = [];
  const rowRe = /(<tr\b[^>]*\bdata-color\b[^>]*>)([\s\S]*?)<\/tr>/g;
  let m;
  while ((m = rowRe.exec(t[1]))) {
    const inner = m[2];
    const th = inner.match(/<th\b[^>]*scope="row"[^>]*>([\s\S]*?)<\/th>/);
    const td = inner.match(/<td\b[^>]*>([\s\S]*?)<\/td>/);
    const code = inner.match(/<code\b[^>]*class="[^"]*\bhex\b[^"]*"[^>]*\bdata-hex-text\b[^>]*>([\s\S]*?)<\/code>/);
    const btn = inner.match(/<button\b[^>]*\bdata-copy-hex\b[^>]*>/);
    rows.push({
      attrs: parseAttrs(m[1]),
      th: th ? stripTags(th[1].replace(/<span class="tok[\s\S]*?<\/span>/, '')).trim() : null,
      firstTd: td ? stripTags(td[1]).trim() : null,
      swatch: /<span\b[^>]*class="[^"]*\bswatch\b/.test(inner),
      hexText: code ? stripTags(code[1]).trim() : null,
      copyBtn: btn ? parseAttrs(btn[0]) : null,
    });
  }
  return rows;
}

// Returns the list of problems for a row (empty = complete metadata).
function rowProblems(r) {
  const p = [];
  const a = r.attrs;
  if (!a['data-name']?.trim()) p.push('empty data-name');
  if (!a['data-function']?.trim()) p.push('empty data-function');
  if (!HEX_RE.test(a['data-hex'] ?? '')) p.push('invalid data-hex');
  if (!['base', 'semantic'].includes(a['data-category'])) p.push('invalid data-category');
  if (!['dark', 'light'].includes(a['data-mode'])) p.push('invalid data-mode');
  if (!r.th) p.push('th[scope=row] missing/empty');
  else if (r.th !== a['data-name']) p.push('th differs from data-name');
  if (!r.firstTd) p.push('role (first td) missing/empty');
  else if (r.firstTd !== a['data-function']) p.push('td differs from data-function');
  if (!r.swatch) p.push('span.swatch missing');
  if (r.hexText !== a['data-hex']) p.push('code.hex differs from data-hex');
  if (!r.copyBtn) p.push('button[data-copy-hex] missing');
  else if (r.copyBtn['data-copy-hex'] !== a['data-hex']) p.push('data-copy-hex differs from data-hex');
  return p;
}

const pick = (arr) => arr[Math.floor(Math.random() * arr.length)];
const randHex = () =>
  '#' + Array.from({ length: 6 }, () => '0123456789ABCDEF'[Math.floor(Math.random() * 16)]).join('');

function validRow() {
  const hex = randHex();
  const name = 'Color ' + Math.floor(Math.random() * 1e6);
  const fn = 'Role ' + Math.floor(Math.random() * 1e6);
  return {
    attrs: {
      'data-color': '', 'data-name': name, 'data-function': fn, 'data-hex': hex,
      'data-category': pick(['base', 'semantic']), 'data-mode': pick(['dark', 'light']),
    },
    th: name, firstTd: fn, swatch: true, hexText: hex, copyBtn: { 'data-copy-hex': hex },
  };
}

// ---------- tests ----------
const html = readFileSync(HTML_PATH, 'utf8');
const rows = parsePaletteRows(html);

test('color-table contains 16 tr[data-color] rows', () => {
  assert.equal(rows.length, 16);
});

test('Property 2: randomly sampled rows have complete metadata', () => {
  assert.ok(rows.length > 0, 'no rows found');
  for (let i = 0; i < ITERATIONS; i++) {
    const r = pick(rows);
    const problems = rowProblems(r);
    assert.deepEqual(problems, [], `${r.attrs['data-name']}: ${problems.join('; ')}`);
  }
});

test('Property 2: all rows have unique names and HEX values', () => {
  const names = new Set(rows.map((r) => r.attrs['data-name']));
  const hexes = new Set(rows.map((r) => r.attrs['data-hex']));
  assert.equal(names.size, rows.length);
  assert.equal(hexes.size, rows.length);
});

test('checker accepts complete synthetic rows', () => {
  for (let i = 0; i < ITERATIONS; i++) assert.deepEqual(rowProblems(validRow()), []);
});

test('checker rejects synthetic rows with incomplete metadata', () => {
  const breakers = [
    (r) => { r.attrs['data-name'] = pick(['', '   ']); },
    (r) => { r.attrs['data-function'] = pick(['', '  ']); },
    (r) => { r.attrs['data-hex'] = pick(['', '#FFF', '#GGGGGG', '#abcdef', 'D4AF37', '#D4AF378']); },
    (r) => { delete r.attrs['data-hex']; },
    (r) => { r.attrs['data-category'] = 'other'; },
    (r) => { r.attrs['data-mode'] = 'auto'; },
    (r) => { r.th = null; },
    (r) => { r.firstTd = ''; },
    (r) => { r.swatch = false; },
    (r) => { r.hexText = null; },
    (r) => { r.copyBtn = null; },
  ];
  for (let i = 0; i < ITERATIONS; i++) {
    const r = validRow();
    pick(breakers)(r);
    assert.notDeepEqual(rowProblems(r), [], 'incomplete row should be rejected');
  }
});
