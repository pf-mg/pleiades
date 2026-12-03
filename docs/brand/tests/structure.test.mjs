// Structure and local resource tests for the Pleiades Brand Guide.
// Run: node --test docs/brand/tests/structure.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, existsSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const BRAND_DIR = join(dirname(fileURLToPath(import.meta.url)), '..');
const ASSETS_DIR = join(BRAND_DIR, 'assets');
const html = readFileSync(join(BRAND_DIR, 'pleiades-brand-guide.html'), 'utf8');
const tokensCss = readFileSync(join(ASSETS_DIR, 'pleiades-tokens.css'), 'utf8');

// ---------- Helpers ----------

/** Remote value: http(s):// or protocol-relative (//). */
export function isRemote(value) {
  return /^\s*(?:https?:)?\/\//i.test(value);
}

/**
 * Extracts resource references: href/src attributes, url(...) and @import.
 * xmlns attributes are not captured (XML namespaces are not resources).
 */
export function extractResourceRefs(text) {
  const refs = [];
  for (const m of text.matchAll(/(?:^|[\s"'<])(?:href|src|xlink:href)\s*=\s*(?:"([^"]*)"|'([^']*)')/gi)) {
    refs.push(m[1] ?? m[2]);
  }
  for (const m of text.matchAll(/url\(\s*(?:"([^"]*)"|'([^']*)'|([^)\s]*))\s*\)/gi)) {
    refs.push(m[1] ?? m[2] ?? m[3]);
  }
  for (const m of text.matchAll(/@import\s+(?:url\()?\s*["']([^"']+)["']/gi)) {
    refs.push(m[1]);
  }
  return refs;
}

export function remoteRefs(text) {
  return extractResourceRefs(text).filter(isRemote);
}

const countWords = (s) => s.trim().split(/\s+/).filter(Boolean).length;
const hasId = (id) => new RegExp(`\\sid\\s*=\\s*["']${id}["']`).test(html);
const randInt = (n) => Math.floor(Math.random() * n);
const randStr = (len) => {
  const chars = 'abcdefghijklmnopqrstuvwxyz0123456789-_';
  let s = '';
  for (let i = 0; i < len; i++) s += chars[randInt(chars.length)];
  return s;
};

// ---------- Property 8 ----------

test('Property 8: detector tells local URLs from remote ones (≥100 iterations)', () => {
  const localPrefixes = ['', './', '../', 'assets/', 'assets/fonts/', '#', '/'];
  const remotePrefixes = ['http://', 'https://', 'HTTPS://', '//'];
  const templates = [
    (u) => `<a href="${u}">x</a>`,
    (u) => `<img src='${u}'>`,
    (u) => `<style>@font-face{src:url("${u}")}</style>`,
    (u) => `.a{background:url(${u})}`,
    (u) => `<style>@import "${u}";</style>`,
  ];
  for (let i = 0; i < 150; i++) {
    const path = randStr(1 + randInt(12)) + ['.svg', '.css', '.woff2', ''][randInt(4)];
    const tpl = templates[randInt(templates.length)];
    const local = localPrefixes[randInt(localPrefixes.length)] + path;
    const remote = remotePrefixes[randInt(remotePrefixes.length)] + randStr(8) + '.com/' + path;
    assert.deepEqual(remoteRefs(tpl(local)), [], `local marked as remote: ${local}`);
    assert.deepEqual(remoteRefs(tpl(remote)), [remote], `remote not detected: ${remote}`);
  }
  // XML namespace is not a resource
  assert.deepEqual(remoteRefs('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"></svg>'), []);
});

test('Property 8: HTML, token CSS and SVGs reference local resources only', () => {
  const svgFiles = readdirSync(ASSETS_DIR).filter((f) => f.endsWith('.svg'));
  assert.ok(svgFiles.length >= 6);
  assert.deepEqual(remoteRefs(html), [], 'HTML with remote resource');
  assert.deepEqual(remoteRefs(tokensCss), [], 'token CSS with remote resource');
  for (const f of svgFiles) {
    const svg = readFileSync(join(ASSETS_DIR, f), 'utf8');
    assert.deepEqual(remoteRefs(svg), [], `${f} with remote resource`);
  }
});

test('Property 8: local file references (href/src/url) exist on disk', () => {
  const missing = [];
  for (const ref of extractResourceRefs(html)) {
    if (!ref || ref.startsWith('#') || /^(?:data|mailto|tel|javascript):/i.test(ref)) continue;
    const clean = ref.split(/[#?]/)[0];
    if (!clean) continue;
    if (!existsSync(join(BRAND_DIR, clean))) missing.push(ref);
  }
  assert.deepEqual(missing, []);
});

// ---------- Examples ----------

test('document is in English and has no remote <script src>', () => {
  assert.match(html, /<html[^>]*\slang="en"/);
  assert.doesNotMatch(html, /<script[^>]*\ssrc\s*=\s*["']?(?:https?:)?\/\//i);
});

test('single official symbol: article#concept-1[data-approved] with label and description ≤ 60 words', () => {
  const concepts = [...html.matchAll(/<article\b[^>]*>/g)]
    .map((m) => m[0])
    .filter((tag) => /class="[^"]*\bconcept\b[^"]*"/.test(tag));
  assert.equal(concepts.length, 1);
  assert.match(concepts[0], /\sid="concept-1"/);
  assert.match(concepts[0], /\sdata-approved="true"/);
  assert.doesNotMatch(html, /\sid="concept-[23]"/);
  assert.doesNotMatch(html, /data-recommended/);
  assert.doesNotMatch(html, /recommended|3 options/i);
  const start = html.indexOf(concepts[0]);
  const block = html.slice(start, html.indexOf('</article>', start));
  assert.match(block, /<span[^>]*class="[^"]*\bbadge\b[^"]*"[^>]*>\s*Approved mark\s*<\/span>/);
  const m = block.match(/<p[^>]*class="[^"]*concept-description[^"]*"[^>]*>([\s\S]*?)<\/p>/);
  assert.ok(m, 'concept-1 without p.concept-description');
  const words = countWords(m[1].replace(/<[^>]+>/g, ' '));
  assert.ok(words > 0 && words <= 60, `description with ${words} words`);
});

test('Req 1: section #concepts "Official symbol" with .official > concept-1 in dark and light mode', () => {
  const start = html.search(/<section[^>]*\sid="concepts"/);
  assert.ok(start >= 0);
  const section = html.slice(start, html.indexOf('</section>', start));
  assert.match(section, /<h2[^>]*>\s*Official symbol\s*<\/h2>/);
  const off = section.search(/<div[^>]*class="official"/);
  assert.ok(off >= 0, 'div.official missing');
  const tail = section.slice(off);
  assert.match(tail, /<article\b[^>]*id="concept-1"[^>]*data-approved="true"/);
  const art = tail.slice(0, tail.indexOf('</article>'));
  assert.match(art, /Faithful Constellation/);
  assert.match(art, /<figure[^>]*class="mode-dark"/);
  assert.match(art, /<figure[^>]*class="mode-light"/);
});

test('docs/brand/README.md exists with key sections', () => {
  const p = join(BRAND_DIR, 'README.md');
  assert.ok(existsSync(p));
  const md = readFileSync(p, 'utf8');
  for (const h of ['Palette', 'Typography', 'Usage rules', 'How to open the guide', 'How to run the tests']) {
    assert.match(md, new RegExp(`^##\\s+${h}`, 'm'), `README missing section ${h}`);
  }
});

test('6 brand SVGs and token CSS exist', () => {
  for (const f of ['symbol-dark.svg', 'symbol-light.svg', 'favicon-dark.svg', 'favicon-light.svg', 'logo-dark.svg', 'logo-light.svg', 'pleiades-tokens.css']) {
    assert.ok(existsSync(join(ASSETS_DIR, f)), `${f} missing`);
  }
});

test('Favicon at 16, 32 and 48 px in section #symbol', () => {
  const start = html.search(/<section[^>]*\sid="symbol"/);
  assert.ok(start >= 0);
  const end = html.indexOf('</section>', start);
  const section = html.slice(start, end);
  const sizes = new Set();
  for (const m of section.matchAll(/<img\b[^>]*src="[^"]*favicon-[^"]*"[^>]*>/g)) {
    const w = m[0].match(/\swidth="(\d+)"/);
    const h = m[0].match(/\sheight="(\d+)"/);
    assert.ok(w && h && w[1] === h[1], `favicon without a square size: ${m[0]}`);
    sizes.add(Number(w[1]));
  }
  for (const s of [16, 32, 48]) assert.ok(sizes.has(s), `favicon ${s}px missing`);
});

test('5 UI component types present', () => {
  const found = new Set([...html.matchAll(/\sdata-ui-component="([^"]+)"/g)].map((m) => m[1]));
  for (const c of ['primary-button', 'secondary-button', 'text-field', 'status-tag', 'card']) {
    assert.ok(found.has(c), `component ${c} missing`);
  }
});

test('6 navigation anchors with an existing target', () => {
  const anchors = ['concepts', 'logo', 'symbol', 'palette', 'typography', 'applications'];
  const nav = html.match(/<nav\b[\s\S]*?<\/nav>/)[0];
  for (const a of anchors) {
    assert.ok(nav.includes(`href="#${a}"`), `nav missing #${a}`);
    assert.ok(hasId(a), `target #${a} does not exist`);
  }
});

test('legal notes present (section #notes)', () => {
  assert.ok(/<section[^>]*\sid="notes"/.test(html));
});

test('icon note: old icon removed and official brand in docs/brand/assets', () => {
  const start = html.search(/<section[^>]*\sid="notes"/);
  const notes = html.slice(start, html.indexOf('</section>', start));
  assert.ok(notes.includes('docs/brand/assets/'));
  assert.ok(/old icon[\s\S]*was removed/.test(notes));
  assert.ok(/new materials must use the new identity/i.test(notes));
  assert.ok(!/presentations|apresenta/i.test(notes));
});

test('local guide fonts exist in docs/brand/assets/fonts with a license note', () => {
  const fontsDir = join(ASSETS_DIR, 'fonts');
  for (const f of ['fraunces-latin-wght-normal.woff2', 'hanken-grotesk-latin-wght-normal.woff2', 'hanken-grotesk-latin-wght-italic.woff2', 'jetbrains-mono-latin-400-normal.woff2', 'LICENSES.md']) {
    assert.ok(existsSync(join(fontsDir, f)), `fonts/${f} missing`);
  }
  assert.match(readFileSync(join(fontsDir, 'LICENSES.md'), 'utf8'), /OFL-1\.1/);
  assert.doesNotMatch(html, /presentations/);
});

test('table#token-list lists tokens that exist in pleiades-tokens.css', () => {
  const start = html.search(/<table[^>]*\sid="token-list"/);
  assert.ok(start >= 0);
  const table = html.slice(start, html.indexOf('</table>', start));
  const rows = [...table.matchAll(/<tr\b[^>]*\sdata-token(?:\s|=|>)[^>]*>/g)].map((m) => m[0]);
  assert.ok(rows.length > 0);
  const defined = new Set([...tokensCss.matchAll(/(--[\w-]+)\s*:/g)].map((m) => m[1]));
  for (const row of rows) {
    const name = row.match(/\sdata-token-name="([^"]+)"/)?.[1];
    assert.ok(name, `row without data-token-name: ${row}`);
    assert.ok(defined.has(name), `${name} not defined in pleiades-tokens.css`);
  }
});
