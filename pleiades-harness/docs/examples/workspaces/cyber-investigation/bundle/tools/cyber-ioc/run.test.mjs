import assert from 'node:assert/strict';
import test from 'node:test';
import { defang, execute, extractIocs, refang } from './run.mjs';

test('defang e refang são reversíveis para indicadores usuais', () => {
  const original = 'https://Example.COM/a e admin@example.com';
  assert.equal(refang(defang(original)), original);
});

test('extrai e normaliza indicadores sem duplicar hostname de URL', () => {
  const sha256 = 'A'.repeat(64);
  const iocs = extractIocs(`Acesse hxxps://Example[.]com/path e 192[.]0[.]2[.]10. Hash ${sha256}`);
  assert.deepEqual(iocs.map(({ type, value }) => ({ type, value })), [
    { type: 'ipv4', value: '192.0.2.10' },
    { type: 'url', value: 'https://example.com/path' },
    { type: 'sha256', value: 'a'.repeat(64) },
  ]);
});

test('rejeita IPv4 fora da faixa', () => {
  assert.equal(extractIocs('999.1.1.1').some((ioc) => ioc.type === 'ipv4'), false);
});

test('execute informa que não houve consulta externa', () => {
  const output = execute({ operation: 'extract', text: 'analyst@example.org' });
  assert.match(output.model_text, /Nenhuma consulta externa/);
  assert.equal(output.iocs[0].type, 'email');
});
