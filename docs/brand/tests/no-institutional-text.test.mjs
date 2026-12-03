// Feature: public-neutrality, ausência de termos institucionais nos ativos de marca
// **Validates: Requirements 5.4, 5.5**
// Os termos reais vêm do Terms_File (NEUTRALITY_TERMS_FILE ou ~/.neutrality/terms.txt).
// Os testes de propriedade do detector usam termos sintéticos gerados aqui.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import { homedir } from 'node:os';

const brandDir = join(dirname(fileURLToPath(import.meta.url)), '..');
const ITERATIONS = 200;

// Normaliza como o scanner (casefold, sem diacríticos) e também decodifica
// entidades HTML comuns e colapsa espaços.
function normalize(s) {
  return s
    .replace(/&nbsp;/gi, ' ')
    .replace(/&#(?:x([0-9a-f]+)|(\d+));/gi, (_, hex, dec) =>
      String.fromCodePoint(hex ? parseInt(hex, 16) : parseInt(dec, 10)))
    .replace(/&([a-z])(?:acute|grave|circ|tilde|cedil|uml);/gi, '$1')
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/\s+/g, ' ');
}

function containsTerm(s, terms) {
  const text = normalize(s);
  return terms.some((t) => text.includes(t));
}

// ---- Terms_File ----
function resolveTermsPath() {
  const configured = process.env.NEUTRALITY_TERMS_FILE;
  if (configured) return configured;
  const fallback = join(homedir(), '.neutrality', 'terms.txt');
  return existsSync(fallback) ? fallback : null;
}

function loadTerms() {
  const path = resolveTermsPath();
  if (!path) return { terms: [], reason: 'NEUTRALITY_TERMS_FILE não definido e ~/.neutrality/terms.txt ausente' };
  let raw;
  try {
    raw = readFileSync(path, 'utf8');
  } catch {
    return { terms: [], reason: 'arquivo de termos ilegível' };
  }
  const terms = raw
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith('#'))
    .map((l) => normalize(l))
    .filter(Boolean);
  return terms.length ? { terms, reason: '' } : { terms, reason: 'arquivo de termos sem termos' };
}

const { terms: realTerms, reason: skipReason } = loadTerms();

// ---- Geração aleatória para validar o detector (termos sintéticos) ----
const rnd = (n) => Math.floor(Math.random() * n);
const pick = (arr) => arr[rnd(arr.length)];

function randomCase(s) {
  return [...s].map((c) => (Math.random() < 0.5 ? c.toUpperCase() : c.toLowerCase())).join('');
}

const FIRST = ['Zéfiro', 'Zefiro', 'ZÉFIRO', 'ZEFIRO', 'zéfiro', 'zefiro'];
const SECOND = ['Quartzo', 'QUARTZO', 'quartzo'];
const SYNTH_TERM = normalize('zefiro quartzo');

function synthVariant() {
  const sep = pick([' ', '  ', '\n', '\t', ' \u00a0', '&nbsp;']);
  const text = pick(FIRST) + sep + pick(SECOND);
  return Math.random() < 0.5 ? randomCase(text) : text;
}

const FILLER = ['Pleiades', 'Alcyone', 'estrela', '<title>', '</title>', 'aria-label="', '"', 'quartzo', 'zéfiro', 'Concept', ' ', '\n'];
function randomText() {
  let out = '';
  for (let i = 0, n = rnd(8); i < n; i++) out += pick(FILLER);
  return out;
}

test('detector: variações de caixa, acentos e espaços de um termo sintético são detectadas', () => {
  for (let i = 0; i < ITERATIONS; i++) {
    const text = randomText() + synthVariant() + randomText();
    assert.ok(containsTerm(text, [SYNTH_TERM]), `não detectou: ${JSON.stringify(text)}`);
  }
});

test('detector: textos sem a expressão completa não são sinalizados', () => {
  for (let i = 0; i < ITERATIONS; i++) {
    const neutral = () => randomText().replace(/quartzo|zéfiro/g, 'x');
    const text = neutral() + pick(['Zéfiro', 'quartzo']) + ' Pleiades ' + pick(['Quartzo', 'zefiro']) + neutral();
    assert.ok(!containsTerm(text, [SYNTH_TERM]), `falso positivo: ${JSON.stringify(text)}`);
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

test('bloco do símbolo oficial e defs do HTML não contêm termos do Terms_File', (t) => {
  if (!realTerms.length) return t.skip(`sem lista de termos: ${skipReason}`);
  for (const [i, block] of [...conceptBlocks, ...defsBlocks].entries()) {
    assert.ok(!containsTerm(block, realTerms), `bloco de marca #${i} contém termo configurado`);
  }
});

// ---- SVGs ----
const svgFiles = ['symbol', 'favicon', 'logo'].flatMap((n) => ['dark', 'light'].map((t) => `${n}-${t}.svg`));

test('os 6 SVGs (incluindo title e aria-label) não contêm termos do Terms_File', (t) => {
  if (!realTerms.length) return t.skip(`sem lista de termos: ${skipReason}`);
  for (const f of svgFiles) {
    const svg = readFileSync(join(brandDir, 'assets', f), 'utf8');
    assert.ok(!containsTerm(svg, realTerms), `${f} contém termo configurado`);
  }
});
