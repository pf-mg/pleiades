// Testes de estrutura e recursos locais do Guia de Marca Pleiades.
// Executar: node --test docs/brand/tests/structure.test.mjs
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

/** Valor remoto: http(s):// ou protocolo relativo (//). */
export function isRemote(value) {
  return /^\s*(?:https?:)?\/\//i.test(value);
}

/**
 * Extrai referências de recursos: atributos href/src, url(...) e @import.
 * Atributos xmlns não são capturados (namespaces XML não são recursos).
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

test('Property 8: detector distingue URLs locais de remotas (≥100 iterações)', () => {
  const localPrefixes = ['', './', '../', 'assets/', '../presentations/assets/', '#', '/'];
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
    assert.deepEqual(remoteRefs(tpl(local)), [], `local marcado como remoto: ${local}`);
    assert.deepEqual(remoteRefs(tpl(remote)), [remote], `remoto não detectado: ${remote}`);
  }
  // namespace XML não é recurso
  assert.deepEqual(remoteRefs('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"></svg>'), []);
});

test('Property 8: HTML, CSS de tokens e SVGs só referenciam recursos locais', () => {
  const svgFiles = readdirSync(ASSETS_DIR).filter((f) => f.endsWith('.svg'));
  assert.ok(svgFiles.length >= 6);
  assert.deepEqual(remoteRefs(html), [], 'HTML com recurso remoto');
  assert.deepEqual(remoteRefs(tokensCss), [], 'CSS de tokens com recurso remoto');
  for (const f of svgFiles) {
    const svg = readFileSync(join(ASSETS_DIR, f), 'utf8');
    assert.deepEqual(remoteRefs(svg), [], `${f} com recurso remoto`);
  }
});

test('Property 8: referências locais de arquivo (href/src/url) existem em disco', () => {
  const missing = [];
  for (const ref of extractResourceRefs(html)) {
    if (!ref || ref.startsWith('#') || /^(?:data|mailto|tel|javascript):/i.test(ref)) continue;
    const clean = ref.split(/[#?]/)[0];
    if (!clean) continue;
    if (!existsSync(join(BRAND_DIR, clean))) missing.push(ref);
  }
  assert.deepEqual(missing, []);
});

// ---------- Exemplos ----------

test('documento em pt-BR e sem <script src> remoto', () => {
  assert.match(html, /<html[^>]*\slang="pt-BR"/);
  assert.doesNotMatch(html, /<script[^>]*\ssrc\s*=\s*["']?(?:https?:)?\/\//i);
});

test('símbolo oficial único: article#concept-1[data-approved] com rótulo e descrição ≤ 60 palavras', () => {
  const concepts = [...html.matchAll(/<article\b[^>]*>/g)]
    .map((m) => m[0])
    .filter((tag) => /class="[^"]*\bconcept\b[^"]*"/.test(tag));
  assert.equal(concepts.length, 1);
  assert.match(concepts[0], /\sid="concept-1"/);
  assert.match(concepts[0], /\sdata-approved="true"/);
  assert.doesNotMatch(html, /\sid="concept-[23]"/);
  assert.doesNotMatch(html, /data-recommended/);
  assert.doesNotMatch(html, /recomendad|3 op(?:ç|c)(?:õ|o)es/i);
  const start = html.indexOf(concepts[0]);
  const block = html.slice(start, html.indexOf('</article>', start));
  assert.match(block, /<span[^>]*class="[^"]*\bbadge\b[^"]*"[^>]*>\s*Marca aprovada\s*<\/span>/);
  const m = block.match(/<p[^>]*class="[^"]*concept-descricao[^"]*"[^>]*>([\s\S]*?)<\/p>/);
  assert.ok(m, 'concept-1 sem p.concept-descricao');
  const words = countWords(m[1].replace(/<[^>]+>/g, ' '));
  assert.ok(words > 0 && words <= 60, `descrição com ${words} palavras`);
});

test('Req 1: seção #conceitos "Símbolo oficial" com .official > concept-1 em modo escuro e claro', () => {
  const start = html.search(/<section[^>]*\sid="conceitos"/);
  assert.ok(start >= 0);
  const section = html.slice(start, html.indexOf('</section>', start));
  assert.match(section, /<h2[^>]*>\s*Símbolo oficial\s*<\/h2>/);
  const off = section.search(/<div[^>]*class="official"/);
  assert.ok(off >= 0, 'div.official ausente');
  const tail = section.slice(off);
  assert.match(tail, /<article\b[^>]*id="concept-1"[^>]*data-approved="true"/);
  const art = tail.slice(0, tail.indexOf('</article>'));
  assert.match(art, /Constelação Fiel/);
  assert.match(art, /<figure[^>]*class="mode-dark"/);
  assert.match(art, /<figure[^>]*class="mode-light"/);
});

test('docs/brand/README.md existe com seções-chave', () => {
  const p = join(BRAND_DIR, 'README.md');
  assert.ok(existsSync(p));
  const md = readFileSync(p, 'utf8');
  for (const h of ['Paleta', 'Tipografia', 'Regras de uso', 'Como abrir o guia', 'Como rodar os testes']) {
    assert.match(md, new RegExp(`^##\\s+${h}`, 'm'), `README sem seção ${h}`);
  }
});

test('6 SVGs de marca e CSS de tokens existem', () => {
  for (const f of ['symbol-dark.svg', 'symbol-light.svg', 'favicon-dark.svg', 'favicon-light.svg', 'logo-dark.svg', 'logo-light.svg', 'pleiades-tokens.css']) {
    assert.ok(existsSync(join(ASSETS_DIR, f)), `${f} ausente`);
  }
});

test('Favicon em 16, 32 e 48 px na seção #simbolo', () => {
  const start = html.search(/<section[^>]*\sid="simbolo"/);
  assert.ok(start >= 0);
  const end = html.indexOf('</section>', start);
  const section = html.slice(start, end);
  const sizes = new Set();
  for (const m of section.matchAll(/<img\b[^>]*src="[^"]*favicon-[^"]*"[^>]*>/g)) {
    const w = m[0].match(/\swidth="(\d+)"/);
    const h = m[0].match(/\sheight="(\d+)"/);
    assert.ok(w && h && w[1] === h[1], `favicon sem tamanho quadrado: ${m[0]}`);
    sizes.add(Number(w[1]));
  }
  for (const s of [16, 32, 48]) assert.ok(sizes.has(s), `favicon ${s}px ausente`);
});

test('5 tipos de componente de UI presentes', () => {
  const found = new Set([...html.matchAll(/\sdata-ui-component="([^"]+)"/g)].map((m) => m[1]));
  for (const c of ['botao-primario', 'botao-secundario', 'campo-texto', 'etiqueta-status', 'cartao']) {
    assert.ok(found.has(c), `componente ${c} ausente`);
  }
});

test('6 âncoras da navegação com destino existente', () => {
  const anchors = ['conceitos', 'logomarca', 'simbolo', 'paleta', 'tipografia', 'aplicacoes'];
  const nav = html.match(/<nav\b[\s\S]*?<\/nav>/)[0];
  for (const a of anchors) {
    assert.ok(nav.includes(`href="#${a}"`), `nav sem #${a}`);
    assert.ok(hasId(a), `destino #${a} inexistente`);
  }
});

test('notas legais presentes (seção #notas)', () => {
  assert.ok(/<section[^>]*\sid="notas"/.test(html));
});

test('nota do ícone: ícone antigo removido e apresentações usam a marca oficial', () => {
  const start = html.search(/<section[^>]*\sid="notas"/);
  const notes = html.slice(start, html.indexOf('</section>', start));
  assert.ok(notes.includes('docs/brand/assets/'));
  assert.ok(/ícone antigo[\s\S]*foi removido/.test(notes));
  assert.ok(/apresentações usam a marca oficial/.test(notes));
  assert.ok(/novas apresentações devem usar a identidade nova/.test(notes));
  assert.ok(!/mantido nas apresenta/.test(notes));
});

test('apresentações: ícone antigo não existe e assets ../brand/assets/* referenciados existem', () => {
  const presDir = join(BRAND_DIR, '..', 'presentations');
  assert.ok(!existsSync(join(presDir, 'assets', 'pleiades-icon.svg')));
  const decks = readdirSync(presDir).filter((f) => f.endsWith('.html'));
  for (const deck of decks) {
    const text = readFileSync(join(presDir, deck), 'utf8');
    assert.ok(!text.includes('pleiades-icon.svg'), `${deck} referencia o ícone antigo`);
    for (const m of text.matchAll(/\.\.\/brand\/assets\/([\w.\-]+)/g)) {
      assert.ok(existsSync(join(ASSETS_DIR, m[1])), `${deck}: asset inexistente ${m[1]}`);
    }
  }
});

test('table#lista-tokens lista tokens que existem em pleiades-tokens.css', () => {
  const start = html.search(/<table[^>]*\sid="lista-tokens"/);
  assert.ok(start >= 0);
  const table = html.slice(start, html.indexOf('</table>', start));
  const rows = [...table.matchAll(/<tr\b[^>]*\sdata-token(?:\s|=|>)[^>]*>/g)].map((m) => m[0]);
  assert.ok(rows.length > 0);
  const defined = new Set([...tokensCss.matchAll(/(--[\w-]+)\s*:/g)].map((m) => m[1]));
  for (const row of rows) {
    const name = row.match(/\sdata-token-name="([^"]+)"/)?.[1];
    assert.ok(name, `linha sem data-token-name: ${row}`);
    assert.ok(defined.has(name), `${name} não definido em pleiades-tokens.css`);
  }
});
