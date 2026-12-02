// Feature: pleiades-visual-identity, Property 7: Ausência do texto "Polícia Federal" em marca
// **Validates: Requirements 7.2**
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const brandDir = join(dirname(fileURLToPath(import.meta.url)), '..');
const ITERATIONS = 200;

// Normaliza: decodifica entidades comuns, remove acentos, minúsculas, colapsa espaços.
function normalize(s) {
  return s
    .replace(/&iacute;/gi, 'í')
    .replace(/&#(?:237|xed);/gi, 'í')
    .replace(/&nbsp;|&#160;|&#xa0;/gi, ' ')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[\s\u00a0]+/g, ' ');
}

function containsPF(s) {
  return /policia ?federal/.test(normalize(s));
}

// ---- Geração aleatória para validar o detector ----
const rnd = (n) => Math.floor(Math.random() * n);
const pick = (arr) => arr[rnd(arr.length)];

function randomCase(s) {
  return [...s].map((c) => (Math.random() < 0.5 ? c.toUpperCase() : c.toLowerCase())).join('');
}

function pfVariant() {
  const first = pick(['Polícia', 'Policia', 'POLÍCIA', 'POLICIA', 'polícia', 'policia']);
  const second = pick(['Federal', 'FEDERAL', 'federal']);
  const sep = pick([' ', '  ', '\n', '\t', ' \u00a0', '&nbsp;']);
  const mixed = Math.random() < 0.5 ? randomCase(first + sep + second) : first + sep + second;
  // randomCase pode alterar o separador de entidade (&nbsp; -> &NBSP;); normalize é case-insensitive.
  return mixed;
}

const FILLER = ['Pleiades', 'Alcyone', 'estrela', '<title>', '</title>', 'aria-label="', '"', 'federal', 'polícia', 'Concept', ' ', '\n'];
function randomText() {
  let out = '';
  for (let i = 0, n = rnd(8); i < n; i++) out += pick(FILLER);
  return out;
}

test('detector: variações de caixa, acentos e espaços de "Polícia Federal" são detectadas', () => {
  for (let i = 0; i < ITERATIONS; i++) {
    const text = randomText() + pfVariant() + randomText();
    assert.ok(containsPF(text), `não detectou: ${JSON.stringify(text)}`);
  }
});

test('detector: textos sem a expressão completa não são sinalizados', () => {
  for (let i = 0; i < ITERATIONS; i++) {
    // "polícia" e "federal" separados por conteúdo intermediário não formam a expressão.
    const neutral = () => [...randomText()].join('').replace(/federal|polícia/g, 'x');
    const text = neutral() + pick(['Polícia', 'federal']) + ' Pleiades ' + pick(['Federal', 'policia']) + neutral();
    assert.ok(!containsPF(text), `falso positivo: ${JSON.stringify(text)}`);
  }
});

// ---- Blocos de marca do HTML ----
const html = readFileSync(join(brandDir, 'pleiades-brand-guide.html'), 'utf8');

const conceptBlocks = [...html.matchAll(/<article\b[^>]*class="concept"[^>]*id="concept-\d+"[\s\S]*?<\/article>/g)].map((m) => m[0]);
const defsBlocks = [...html.matchAll(/<svg\b[^>]*class="svg-defs"[\s\S]*?<\/svg>/g)].map((m) => m[0]);

test('HTML: encontra o bloco do símbolo oficial (concept-1) e as defs compartilhadas', () => {
  assert.equal(conceptBlocks.length, 1);
  assert.match(conceptBlocks[0], /id="concept-1"/);
  assert.ok(defsBlocks.length >= 1);
});

test('Property 7: bloco do símbolo oficial e defs do HTML não contêm "Polícia Federal"', () => {
  for (const [i, block] of [...conceptBlocks, ...defsBlocks].entries()) {
    assert.ok(!containsPF(block), `bloco de marca #${i} contém "Polícia Federal"`);
  }
});

// ---- SVGs ----
const svgFiles = ['symbol', 'favicon', 'logo'].flatMap((n) => ['dark', 'light'].map((t) => `${n}-${t}.svg`));

test('Property 7: os 6 SVGs (incluindo title e aria-label) não contêm "Polícia Federal"', () => {
  for (const f of svgFiles) {
    const svg = readFileSync(join(brandDir, 'assets', f), 'utf8');
    assert.ok(!containsPF(svg), `${f} contém "Polícia Federal"`);
  }
});
