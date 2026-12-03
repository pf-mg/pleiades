// Feature: pleiades-visual-identity, Property 5: Every copy control references the correct HEX
// **Validates: Requirements 4.8**
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const HTML_PATH = join(dirname(fileURLToPath(import.meta.url)), '..', 'pleiades-brand-guide.html');
const ITERATIONS = 150;
const HEX_RE = /^#[0-9A-Fa-f]{6}$/;

// ---------- helpers ----------
const attr = (tag, name) => {
  const m = new RegExp(`\\s${name}="([^"]*)"`).exec(tag);
  return m ? m[1] : null;
};
const codeHex = (html) => {
  const m = /<code[^>]*class="hex"[^>]*>\s*(#[0-9A-Fa-f]{6})\s*<\/code>/.exec(html);
  return m ? m[1] : null;
};
const buttons = (html) =>
  [...html.matchAll(/<button\b[^>]*\sdata-copy-hex="([^"]*)"[^>]*>/g)].map((m) => m[1]);

// Extracts the copy controls with the expected HEX (list of references from the context).
function extractControls(html) {
  const controls = [];
  for (const m of html.matchAll(/<tr\b[^>]*\sdata-color\b[^>]*>[\s\S]*?<\/tr>/g)) {
    const block = m[0];
    const open = /<tr\b[^>]*>/.exec(block)[0];
    for (const copy of buttons(block)) {
      controls.push({ kind: 'color', copy, refs: [attr(open, 'data-hex'), codeHex(block)] });
    }
  }
  const grad = /<div\b[^>]*\sdata-gradient(?=[\s>])[^>]*>/.exec(html);
  const gradTag = grad ? grad[0] : '';
  for (const m of html.matchAll(/<div\b[^>]*\sdata-gradient-stop="(start|end)"[^>]*>[\s\S]*?<\/button>/g)) {
    const which = m[1];
    for (const copy of buttons(m[0])) {
      controls.push({ kind: `gradient-${which}`, copy, refs: [attr(gradTag, `data-${which}`), codeHex(m[0])] });
    }
  }
  for (const m of html.matchAll(/<li\b[^>]*\sdata-semantic\b[^>]*>[\s\S]*?<\/li>/g)) {
    const open = /<li\b[^>]*>/.exec(m[0])[0];
    for (const copy of buttons(m[0])) {
      controls.push({ kind: 'semantic', copy, refs: [attr(open, 'data-hex')] });
    }
  }
  return controls;
}

// Checker: the button HEX equals (case-insensitive) every reference.
const controlOk = (c) =>
  HEX_RE.test(c.copy) &&
  c.refs.length > 0 &&
  c.refs.every((r) => r !== null && r.toUpperCase() === c.copy.toUpperCase());

const html = readFileSync(HTML_PATH, 'utf8');
const controls = extractControls(html);

// ---------- tests ----------
test('structure: 23 copy controls (16 colors, 2 gradient, 5 semantic)', () => {
  assert.equal(buttons(html).length, 23);
  assert.equal(controls.length, 23);
  assert.equal(controls.filter((c) => c.kind === 'color').length, 16);
  assert.equal(controls.filter((c) => c.kind.startsWith('gradient')).length, 2);
  assert.equal(controls.filter((c) => c.kind === 'semantic').length, 5);
});

test('Property 5: randomly sampled buttons reference the correct HEX', () => {
  for (let i = 0; i < ITERATIONS; i++) {
    const c = controls[Math.floor(Math.random() * controls.length)];
    assert.ok(controlOk(c), `HEX mismatch in ${c.kind}: button ${c.copy}, references ${c.refs.join(', ')}`);
  }
  // full sweep
  for (const c of controls) assert.ok(controlOk(c), `HEX mismatch in ${c.kind}: ${c.copy}`);
});

test('checker detects synthetic mismatches', () => {
  const rnd = () => '#' + Math.floor(Math.random() * 0x1000000).toString(16).padStart(6, '0').toUpperCase();
  for (let i = 0; i < ITERATIONS; i++) {
    const a = rnd();
    let b = rnd();
    if (b === a) b = a === '#000000' ? '#000001' : '#000000';
    assert.ok(controlOk({ copy: a, refs: [a, a.toLowerCase()] }));
    assert.ok(!controlOk({ copy: a, refs: [a, b] }));
    assert.ok(!controlOk({ copy: a, refs: [b] }));
    assert.ok(!controlOk({ copy: a, refs: [a, null] }));
    assert.ok(!controlOk({ copy: 'xyz', refs: ['xyz'] }));
  }
});

test('extraction detects a mismatch in synthetic HTML', () => {
  const bad = `<tr data-color data-hex="#111111"><td><code class="hex">#111111</code></td><td><button data-copy-hex="#222222"></button></td></tr>`;
  const [c] = extractControls(bad);
  assert.ok(!controlOk(c));
});

test('status and fallback elements exist', () => {
  assert.match(html, /<p\b[^>]*\bid="copy-status"[^>]*\brole="status"|<p\b[^>]*\brole="status"[^>]*\bid="copy-status"/);
  assert.match(html, /<p\b[^>]*\bid="copy-fallback"[^>]*\bhidden/);
  assert.match(html, /<code\b[^>]*\bid="copy-fallback-hex"/);
});
