import assert from 'node:assert/strict';
import { mkdtempSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { analyzeFile, identifyMagic, shannonEntropy } from './run.mjs';

test('reconhece assinaturas comuns', () => {
  assert.equal(identifyMagic(Buffer.from('%PDF-1.7')).type, 'pdf');
  assert.equal(identifyMagic(Buffer.from([0x4d, 0x5a, 0x90, 0x00])).type, 'pe');
  assert.equal(identifyMagic(Buffer.from([0x0a, 0x0d, 0x0d, 0x0a])).type, 'pcapng');
});

test('entropia de um único símbolo é zero', () => {
  const counts = new Float64Array(256);
  counts[65] = 100;
  assert.equal(shannonEntropy(counts, 100), 0);
});

test('calcula hashes e extrai strings sem alterar o arquivo', () => {
  const root = mkdtempSync(join(tmpdir(), 'pleiades-cyber-triage-'));
  const content = Buffer.from('MZ\u0000example.org\u0000hello-forensics\u0000');
  writeFileSync(join(root, 'sample.bin'), content);
  const result = analyzeFile(root, 'sample.bin', { min_string_length: 6, max_strings: 10 });
  assert.equal(result.magic.type, 'pe');
  assert.equal(result.size_bytes, content.length);
  assert.equal(result.hashes.sha256, '41359aef2334b72ba82c0b49c8c9a239b0badbcc06e9127b041867968b4f72d4');
  assert.deepEqual(result.strings, ['example.org', 'hello-forensics']);
});

test('bloqueia symlink que escapa do workspace', () => {
  const root = mkdtempSync(join(tmpdir(), 'pleiades-cyber-root-'));
  const outside = mkdtempSync(join(tmpdir(), 'pleiades-cyber-outside-'));
  writeFileSync(join(outside, 'secret.bin'), 'secret');
  symlinkSync(join(outside, 'secret.bin'), join(root, 'escape.bin'));
  assert.throws(() => analyzeFile(root, 'escape.bin'), /fora do workspace/);
});
