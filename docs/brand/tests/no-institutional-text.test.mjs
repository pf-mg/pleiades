// Feature: public-neutrality, no institutional terms in the brand assets
// **Validates: Requirements 5.4, 5.5**
// The real terms come from the Terms_File (NEUTRALITY_TERMS_FILE ou ~/.neutrality/terms.txt).
// The detector property tests use synthetic terms generated here.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import { homedir } from 'node:os';

const brandDir = join(dirname(fileURLToPath(import.meta.url)), '..');
const ITERATIONS = 200;

// Normalizes like the scanner (casefold, no diacritics) and also decodes
// common HTML entities and collapses whitespace.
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
  if (!path) return { terms: [], reason: 'NEUTRALITY_TERMS_FILE not set and ~/.neutrality/terms.txt missing' };
  let raw;
  try {
    raw = readFileSync(path, 'utf8');
  } catch {
    return { terms: [], reason: 'terms file unreadable' };
  }
  const terms = raw
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith('#'))
    .map((l) => normalize(l))
    .filter(Boolean);
  return terms.length ? { terms, reason: '' } : { terms, reason: 'terms file has no terms' };
}

const { terms: realTerms, reason: skipReason } = loadTerms();

// ---- Random generation to validate the detector (synthetic terms) ----
const rnd = (n) => Math.floor(Math.random() * n);
const pick = (arr) => arr[rnd(arr.length)];

function randomCase(s) {
  return [...s].map((c) => (Math.random() < 0.5 ? c.toUpperCase() : c.toLowerCase())).join('');
}

const FIRST = ['Zéphyr', 'Zephyr', 'ZÉPHYR', 'ZEPHYR', 'zéphyr', 'zephyr'];
const SECOND = ['Quartz', 'QUARTZ', 'quartz'];
const SYNTH_TERM = normalize('zephyr quartz');

function synthVariant() {
  const sep = pick([' ', '  ', '\n', '\t', ' \u00a0', '&nbsp;']);
  const text = pick(FIRST) + sep + pick(SECOND);
  return Math.random() < 0.5 ? randomCase(text) : text;
}

const FILLER = ['Pleiades', 'Alcyone', 'star', '<title>', '</title>', 'aria-label="', '"', 'quartz', 'zéphyr', 'Concept', ' ', '\n'];
function randomText() {
  let out = '';
  for (let i = 0, n = rnd(8); i < n; i++) out += pick(FILLER);
  return out;
}

test('detector: case, accent and whitespace variations of a synthetic term are detected', () => {
  for (let i = 0; i < ITERATIONS; i++) {
    const text = randomText() + synthVariant() + randomText();
    assert.ok(containsTerm(text, [SYNTH_TERM]), `not detected: ${JSON.stringify(text)}`);
  }
});

test('detector: texts without the full expression are not flagged', () => {
  for (let i = 0; i < ITERATIONS; i++) {
    const neutral = () => randomText().replace(/quartz|zéphyr/g, 'x');
    const text = neutral() + pick(['Zéphyr', 'quartz']) + ' Pleiades ' + pick(['Quartz', 'zephyr']) + neutral();
    assert.ok(!containsTerm(text, [SYNTH_TERM]), `false positive: ${JSON.stringify(text)}`);
  }
});

// ---- Brand blocks in the HTML ----
const html = readFileSync(join(brandDir, 'pleiades-brand-guide.html'), 'utf8');

const conceptBlocks = [...html.matchAll(/<article\b[^>]*class="concept"[^>]*id="concept-\d+"[\s\S]*?<\/article>/g)].map((m) => m[0]);
const defsBlocks = [...html.matchAll(/<svg\b[^>]*class="svg-defs"[\s\S]*?<\/svg>/g)].map((m) => m[0]);

test('HTML: finds the official symbol block (concept-1) and the shared defs', () => {
  assert.equal(conceptBlocks.length, 1);
  assert.match(conceptBlocks[0], /id="concept-1"/);
  assert.ok(defsBlocks.length >= 1);
});

test('official symbol block and HTML defs do not contain Terms_File terms', (t) => {
  if (!realTerms.length) return t.skip(`no terms list: ${skipReason}`);
  for (const [i, block] of [...conceptBlocks, ...defsBlocks].entries()) {
    assert.ok(!containsTerm(block, realTerms), `brand block #${i} contains a configured term`);
  }
});

// ---- SVGs ----
const svgFiles = ['symbol', 'favicon', 'logo'].flatMap((n) => ['dark', 'light'].map((t) => `${n}-${t}.svg`));

test('the 6 SVGs (including title and aria-label) do not contain Terms_File terms', (t) => {
  if (!realTerms.length) return t.skip(`no terms list: ${skipReason}`);
  for (const f of svgFiles) {
    const svg = readFileSync(join(brandDir, 'assets', f), 'utf8');
    assert.ok(!containsTerm(svg, realTerms), `${f} contains a configured term`);
  }
});
