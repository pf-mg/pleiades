// Feature: pleiades-visual-identity, Property 1: SVGs sem raster embutido
// **Validates: Requirements 3.6**
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const ASSETS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'assets');
const SVG_FILES = [
  'symbol-dark.svg', 'symbol-light.svg',
  'favicon-dark.svg', 'favicon-light.svg',
  'logo-dark.svg', 'logo-light.svg',
];
const ITERATIONS = 100;

// Detector: true se o SVG contém raster embutido/referenciado.
function hasRaster(svg) {
  const s = svg.replace(/<!--[\s\S]*?-->/g, '');
  if (/<image\b/i.test(s)) return true;
  if (/data:image\/(png|jpe?g|gif|webp|bmp)/i.test(s)) return true;
  if (/(?:href|src)\s*=\s*["'][^"']*\.(png|jpe?g|gif|webp|bmp)(?:[?#][^"']*)?["']/i.test(s)) return true;
  if (/url\(\s*["']?[^)"']*\.(png|jpe?g|gif|webp|bmp)/i.test(s)) return true;
  return false;
}

const rnd = (n) => Math.floor(Math.random() * n);
const pick = (a) => a[rnd(a.length)];
const num = () => (Math.random() * 200).toFixed(1);
const hex = () => '#' + Array.from({ length: 6 }, () => '0123456789abcdef'[rnd(16)]).join('');

function vectorShape() {
  return pick([
    () => `<circle cx="${num()}" cy="${num()}" r="${num()}" fill="${hex()}"/>`,
    () => `<rect x="${num()}" y="${num()}" width="${num()}" height="${num()}" fill="${hex()}"/>`,
    () => `<path d="M${num()} ${num()} L${num()} ${num()} Z" fill="${hex()}"/>`,
    () => `<text x="${num()}" y="${num()}">Pleiades</text>`,
    () => `<!-- <image href="x.png"/> -->`,
  ])();
}

function rasterShape() {
  const ext = pick(['png', 'jpg', 'jpeg']);
  return pick([
    () => `<image href="data:image/png;base64,iVBORw0KGgo="/>`,
    () => `<image xlink:href="data:image/jpeg;base64,/9j/4AAQ"/>`,
    () => `<IMAGE href="logo.${ext}" width="${num()}"/>`,
    () => `<use href="foto.${ext}"/>`,
    () => `<rect fill="url(data:image/png;base64,AAAA)"/>`,
    () => `<rect style="fill:url('bg.${ext}')"/>`,
  ])();
}

function wrap(children) {
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${num()} ${num()}">${children.join('')}</svg>`;
}

test('detector: SVGs sintéticos vetoriais nunca são sinalizados (≥100 iterações)', () => {
  for (let i = 0; i < ITERATIONS; i++) {
    const svg = wrap(Array.from({ length: 1 + rnd(8) }, vectorShape));
    assert.equal(hasRaster(svg), false, svg);
  }
});

test('detector: SVGs sintéticos com raster sempre são sinalizados (≥100 iterações)', () => {
  for (let i = 0; i < ITERATIONS; i++) {
    const kids = Array.from({ length: rnd(6) }, vectorShape);
    kids.splice(rnd(kids.length + 1), 0, rasterShape());
    const svg = wrap(kids);
    assert.equal(hasRaster(svg), true, svg);
  }
});

test('Property 1: os 6 SVGs reais não contêm raster embutido', () => {
  for (const name of SVG_FILES) {
    const svg = readFileSync(join(ASSETS_DIR, name), 'utf8');
    assert.match(svg, /<svg\b/i, `${name} não é um SVG`);
    assert.equal(hasRaster(svg), false, `${name} contém raster`);
  }
});

test('Property 1: subconjuntos aleatórios dos SVGs reais (≥100 iterações)', () => {
  for (let i = 0; i < ITERATIONS; i++) {
    const name = pick(SVG_FILES);
    const svg = readFileSync(join(ASSETS_DIR, name), 'utf8');
    assert.equal(hasRaster(svg), false, name);
    // Injetar raster deve ser detectado
    const injected = svg.replace(/<\/svg>\s*$/i, rasterShape() + '</svg>');
    assert.equal(hasRaster(injected), true, `${name} + raster`);
  }
});

// ---------- Req. 3.7: sem ciano/azul nos SVGs de marca ----------
// **Validates: Requirements 3.7**
function expandHex(h) {
  return h.length === 3 ? h.split('').map((c) => c + c).join('') : h;
}

function hue(hexColor) {
  const v = expandHex(hexColor);
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(v.slice(i, i + 2), 16) / 255);
  const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
  if (d < 0.08) return null; // neutro
  let h;
  if (max === r) h = ((g - b) / d) % 6;
  else if (max === g) h = (b - r) / d + 2;
  else h = (r - g) / d + 4;
  return (h * 60 + 360) % 360;
}

// Retorna cores proibidas (ciano/azul) usadas em fill/stroke/stop-color/style.
function coldColors(svg) {
  const s = svg.replace(/<!--[\s\S]*?-->/g, '');
  const found = [];
  const re = /(?:fill|stroke|stop-color|flood-color)\s*[=:]\s*["']?\s*#([0-9a-f]{6}|[0-9a-f]{3})\b/gi;
  for (const m of s.matchAll(re)) {
    const hx = m[1].toLowerCase();
    const full = expandHex(hx);
    const h = hue(full);
    if (full === '3fd0e0' || full === '0e7480' || (h !== null && h >= 170 && h <= 260)) found.push('#' + full);
  }
  for (const m of s.matchAll(/(?:fill|stroke|stop-color)\s*[=:]\s*["']?\s*(cyan|aqua|blue|navy|teal|royalblue|skyblue)\b/gi)) {
    found.push(m[1]);
  }
  return found;
}

test('detector 3.7: sinaliza ciano/azul e aceita dourados', () => {
  assert.deepEqual(coldColors('<path fill="#3FD0E0"/>'), ['#3fd0e0']);
  assert.deepEqual(coldColors('<stop stop-color="#0E7480"/>'), ['#0e7480']);
  assert.deepEqual(coldColors('<rect stroke="#2255ff"/>'), ['#2255ff']);
  assert.deepEqual(coldColors('<circle style="fill:#06f"/>'), ['#0066ff']);
  assert.deepEqual(coldColors('<path fill="#D4AF37" stroke="#856A1A"/><stop stop-color="#F2D675"/>'), []);
  assert.deepEqual(coldColors('<rect fill="#0B0C0E"/><rect fill="#F5F1E8"/>'), []);
});

test('Req 3.7: os SVGs de docs/brand/assets não usam ciano nem azul', () => {
  for (const name of SVG_FILES) {
    const svg = readFileSync(join(ASSETS_DIR, name), 'utf8');
    assert.deepEqual(coldColors(svg), [], `${name} usa ciano/azul`);
    assert.doesNotMatch(svg, /#3FD0E0|#0E7480/i, `${name} contém cor de acento ciano`);
  }
});
