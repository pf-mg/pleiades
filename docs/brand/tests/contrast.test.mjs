// Feature: pleiades-visual-identity — testes da função de contraste (WCAG 2.x)
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const HTML_PATH = join(dirname(fileURLToPath(import.meta.url)), '..', 'pleiades-brand-guide.html');

function hexToRgb(hex) {
  const m = /^#([0-9a-f]{6})$/i.exec(hex);
  assert.ok(m, `HEX inválido: ${hex}`);
  const n = parseInt(m[1], 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function relativeLuminance(hex) {
  const [r, g, b] = hexToRgb(hex).map((v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrastRatio(a, b) {
  const la = relativeLuminance(a);
  const lb = relativeLuminance(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

function randomHex() {
  const n = Math.floor(Math.random() * 0x1000000);
  return '#' + n.toString(16).padStart(6, '0').toUpperCase();
}

function parseTable(html, id) {
  const t = new RegExp(`<table[^>]*id="${id}"[\\s\\S]*?</table>`).exec(html);
  assert.ok(t, `tabela #${id} não encontrada`);
  const rows = [];
  for (const m of t[0].matchAll(/<tr\b([^>]*data-contrast-pair[^>]*)>/g)) {
    const attr = (name) => new RegExp(`data-${name}="([^"]*)"`).exec(m[1])?.[1];
    rows.push({
      text: attr('text'),
      bg: attr('bg'),
      role: attr('role'),
      mode: attr('mode'),
      ratio: attr('ratio'),
    });
  }
  return rows;
}

// **Validates: Requirements 4.5, 4.6, 4.7**
test('Property 3: contraste é simétrico e limitado entre 1 e 21', () => {
  const EPS = 1e-9;
  for (let i = 0; i < 200; i++) {
    const a = randomHex();
    const b = randomHex();
    const r = contrastRatio(a, b);
    assert.ok(r >= 1 - EPS && r <= 21 + EPS, `fora de [1,21]: ${a} ${b} = ${r}`);
    assert.ok(Math.abs(r - contrastRatio(b, a)) < EPS, `assimetria: ${a} ${b}`);
    assert.ok(Math.abs(contrastRatio(a, a) - 1) < EPS, `idêntica ≠ 1: ${a}`);
  }
  assert.ok(Math.abs(contrastRatio('#000000', '#FFFFFF') - 21) < 1e-9);
});

// **Validates: Requirements 4.5, 4.6, 4.7**
test('Property 4: pares de texto corrente atendem ao contraste mínimo por modo', () => {
  const html = readFileSync(HTML_PATH, 'utf8');
  const dark = parseTable(html, 'contraste-escuro');
  const light = parseTable(html, 'contraste-claro');
  assert.equal(dark.length, 12, 'contraste-escuro deve ter 12 pares');
  assert.equal(light.length, 4, 'contraste-claro deve ter 4 pares');

  for (const [rows, mode] of [[dark, 'dark'], [light, 'light']]) {
    for (const row of rows) {
      const label = `${row.text} sobre ${row.bg} (${mode})`;
      assert.equal(row.mode, mode, `data-mode incorreto: ${label}`);
      assert.ok(['texto-corrente', 'decorativo'].includes(row.role), `role inválido: ${label}`);
      assert.match(row.ratio, /^\d+\.\d{2}$/, `data-ratio deve ter 2 casas com ponto: ${label}`);
      const computed = contrastRatio(row.text, row.bg);
      assert.ok(
        Math.abs(computed - Number(row.ratio)) <= 0.02,
        `data-ratio inconsistente: ${label} declarado ${row.ratio}, calculado ${computed.toFixed(3)}`
      );
      if (row.role === 'texto-corrente') {
        assert.ok(computed >= 4.5, `texto-corrente abaixo de 4.5: ${label} = ${computed.toFixed(3)}`);
      }
    }
  }
});
