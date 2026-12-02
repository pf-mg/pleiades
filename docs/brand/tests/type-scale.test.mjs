// Feature: pleiades-visual-identity, Property 6: Toda escala tipográfica tem tamanho e peso definidos
// **Valida: Requisitos 5.2**
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const HTML_PATH = join(dirname(fileURLToPath(import.meta.url)), '..', 'pleiades-brand-guide.html');
const FONTS = ['display', 'body', 'mono'];
const MIN_LEVELS = 5;
const ITERATIONS = 100;

// ---- helpers ----
function parseAttrs(tag) {
  const attrs = {};
  for (const m of tag.matchAll(/([\w-]+)\s*=\s*"([^"]*)"/g)) attrs[m[1]] = m[2];
  return attrs;
}

function extractLevels(html) {
  const table = html.match(/<table\b[^>]*\bid="escala-tipografica"[^>]*>[\s\S]*?<\/table>/);
  if (!table) return null;
  const levels = [];
  for (const m of table[0].matchAll(/<tr\b[^>]*\bdata-type-level="[^"]*"[^>]*>/g)) {
    levels.push(parseAttrs(m[0]));
  }
  return levels;
}

const isIntStr = (s) => typeof s === 'string' && /^\d+$/.test(s);

// Returns a list of problems for one level (empty = valid).
function checkLevel(level) {
  const errors = [];
  const name = level['data-type-level'];
  if (!name || !name.trim()) errors.push('nome ausente');
  if (!isIntStr(level['data-size']) || Number(level['data-size']) <= 0) errors.push('data-size inválido');
  const w = level['data-weight'];
  if (!isIntStr(w) || Number(w) < 100 || Number(w) > 900) errors.push('data-weight inválido');
  if (!FONTS.includes(level['data-font'])) errors.push('data-font inválido');
  return errors;
}

const pick = (arr) => arr[Math.floor(Math.random() * arr.length)];
const randInt = (a, b) => a + Math.floor(Math.random() * (b - a + 1));

// ---- tests ----
const html = readFileSync(HTML_PATH, 'utf8');
const levels = extractLevels(html);

test('table#escala-tipografica existe com ≥ 5 níveis', () => {
  assert.ok(levels, 'table#escala-tipografica não encontrada');
  assert.ok(levels.length >= MIN_LEVELS, `esperado ≥ ${MIN_LEVELS} níveis, obtido ${levels.length}`);
});

test('Property 6: níveis amostrados têm tamanho e peso inteiros válidos e fonte conhecida', () => {
  assert.ok(levels && levels.length >= MIN_LEVELS);
  for (let i = 0; i < ITERATIONS; i++) {
    const level = pick(levels);
    const errors = checkLevel(level);
    assert.deepEqual(errors, [], `nível "${level['data-type-level']}": ${errors.join(', ')}`);
  }
});

test('verificador rejeita níveis sintéticos inválidos e aceita válidos', () => {
  for (let i = 0; i < ITERATIONS; i++) {
    const valid = {
      'data-type-level': 'N' + i,
      'data-size': String(randInt(8, 120)),
      'data-weight': String(randInt(100, 900)),
      'data-font': pick(FONTS),
    };
    assert.deepEqual(checkLevel(valid), []);

    const bad = { ...valid };
    const kind = pick(['size-missing', 'size-float', 'size-zero', 'weight-low', 'weight-high', 'weight-text', 'font', 'name']);
    switch (kind) {
      case 'size-missing': delete bad['data-size']; break;
      case 'size-float': bad['data-size'] = '12.5'; break;
      case 'size-zero': bad['data-size'] = '0'; break;
      case 'weight-low': bad['data-weight'] = String(randInt(0, 99)); break;
      case 'weight-high': bad['data-weight'] = String(randInt(901, 2000)); break;
      case 'weight-text': bad['data-weight'] = 'bold'; break;
      case 'font': bad['data-font'] = 'serif'; break;
      case 'name': bad['data-type-level'] = ''; break;
    }
    assert.ok(checkLevel(bad).length > 0, `deveria rejeitar (${kind})`);
  }
});
