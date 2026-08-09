import { resolve, sep } from 'node:path';
import { describe, expect, it } from 'vitest';
import { APPLET_CSP, contentTypeFor, diffStat, isBridgeMethod, isHtmlPath, parseBridgeArgs, resolveAppletFile } from './appletProtocol';

const ROOT = resolve('/tmp/pacotes/spike-teste');

describe('resolveAppletFile — boundary do protocolo pleiades-applet:// (F13 §6.1)', () => {
  it('serve arquivos dentro da pasta do applet', () => {
    expect(resolveAppletFile(ROOT, '/applet/index.html')).toBe(
      [ROOT, 'applet', 'index.html'].join(sep),
    );
    expect(resolveAppletFile(ROOT, 'applet/app.js')).toBe([ROOT, 'applet', 'app.js'].join(sep));
    expect(resolveAppletFile(ROOT, '//applet//styles.css')).toBe(
      [ROOT, 'applet', 'styles.css'].join(sep),
    );
  });

  it('normaliza ./ e ../ internos sem escapar', () => {
    expect(resolveAppletFile(ROOT, '/applet/./index.html')).toBe(
      [ROOT, 'applet', 'index.html'].join(sep),
    );
    // sobe e volta DENTRO da raiz — contido, portanto permitido
    expect(resolveAppletFile(ROOT, '/x/../applet/index.html')).toBe(
      [ROOT, 'applet', 'index.html'].join(sep),
    );
  });

  it('bloqueia path traversal simples e profundo', () => {
    expect(resolveAppletFile(ROOT, '/../segredo.txt')).toBeNull();
    expect(resolveAppletFile(ROOT, '/applet/../../outro-pacote/tool.json')).toBeNull();
    expect(resolveAppletFile(ROOT, '/applet/../../../../../../etc/hosts')).toBeNull();
    expect(resolveAppletFile(ROOT, '..')).toBeNull();
  });

  it('bloqueia traversal percent-encoded (%2e%2e, %2f)', () => {
    expect(resolveAppletFile(ROOT, '/%2e%2e/%2e%2e/etc/hosts')).toBeNull();
    expect(resolveAppletFile(ROOT, '/applet%2f..%2f..%2fetc%2fhosts')).toBeNull();
  });

  it('bloqueia byte nulo, backslash e encoding inválido', () => {
    expect(resolveAppletFile(ROOT, '/applet/%00index.html')).toBeNull();
    expect(resolveAppletFile(ROOT, '/applet\\..\\..\\windows')).toBeNull();
    expect(resolveAppletFile(ROOT, '/%zz')).toBeNull();
  });

  it('bloqueia a raiz vazia (nunca servir diretório)', () => {
    expect(resolveAppletFile(ROOT, '/')).toBeNull();
    expect(resolveAppletFile(ROOT, '')).toBeNull();
    expect(resolveAppletFile(ROOT, '/.')).toBeNull();
  });
});

describe('contentTypeFor / isHtmlPath', () => {
  it('mapeia extensões conhecidas e cai em octet-stream', () => {
    expect(contentTypeFor('a/index.html')).toContain('text/html');
    expect(contentTypeFor('a/app.JS')).toContain('text/javascript');
    expect(contentTypeFor('a/ok.svg')).toBe('image/svg+xml');
    expect(contentTypeFor('a/binario.xyz')).toBe('application/octet-stream');
    expect(contentTypeFor('sem-extensao')).toBe('application/octet-stream');
  });

  it('identifica HTML para injeção de CSP', () => {
    expect(isHtmlPath('x/index.html')).toBe(true);
    expect(isHtmlPath('x/INDEX.HTM')).toBe(true);
    expect(isHtmlPath('x/app.js')).toBe(false);
  });
});

describe('CSP do applet (F13 §6.3)', () => {
  it('nega tudo por padrão e limita conexões à origem local do applet', () => {
    expect(APPLET_CSP).toContain("default-src 'none'");
    expect(APPLET_CSP).toContain("connect-src 'self'");
    expect(APPLET_CSP).not.toContain('http:');
    expect(APPLET_CSP).not.toContain('https:');
  });
});

describe('validação zod por método do bridge (F13 Fase 3, §9)', () => {
  it('método desconhecido não é bridge method (fail closed)', () => {
    expect(isBridgeMethod('workspace.read')).toBe(true);
    expect(isBridgeMethod('workspace.delete')).toBe(false);
    expect(isBridgeMethod('__proto__')).toBe(false);
    expect(isBridgeMethod(42)).toBe(false);
  });

  it('workspace.read/write exigem path válido', () => {
    expect(parseBridgeArgs('workspace.read', { path: 'a.txt' }).ok).toBe(true);
    expect(parseBridgeArgs('workspace.read', {}).ok).toBe(false);
    expect(parseBridgeArgs('workspace.read', { path: '' }).ok).toBe(false);
    expect(parseBridgeArgs('workspace.write', { path: 'a.txt', content: 'x' }).ok).toBe(true);
    expect(parseBridgeArgs('workspace.write', { path: 'a.txt' }).ok).toBe(false);
    expect(parseBridgeArgs('workspace.write', { path: 'a.txt', content: 7 }).ok).toBe(false);
  });

  it('infer exige messages não vazias com roles válidos', () => {
    expect(parseBridgeArgs('infer', { messages: [{ role: 'user', content: 'oi' }] }).ok).toBe(true);
    expect(parseBridgeArgs('infer', { messages: [] }).ok).toBe(false);
    expect(parseBridgeArgs('infer', { messages: [{ role: 'system', content: 'x' }] }).ok).toBe(false);
    expect(parseBridgeArgs('infer', {}).ok).toBe(false);
  });

  it('tools.run exige nome [a-z0-9_] e defaulta args', () => {
    const ok = parseBridgeArgs('tools.run', { name: 'hash_arquivo' });
    expect(ok.ok).toBe(true);
    if (ok.ok) expect(ok.args.args).toEqual({});
    expect(parseBridgeArgs('tools.run', { name: 'Maiuscula' }).ok).toBe(false);
  });

  it('storage.set aceita valor arbitrário; storage.get exige key', () => {
    expect(parseBridgeArgs('storage.set', { key: 'k', value: { a: [1] } }).ok).toBe(true);
    expect(parseBridgeArgs('storage.get', {}).ok).toBe(false);
  });
});

describe('diffStat (texto do gate de escrita)', () => {
  it('conta linhas adicionadas e removidas', () => {
    expect(diffStat('a\nb\nc', 'a\nX\nc\nd')).toBe('+2 −1 linhas (3 → 4)');
    expect(diffStat('', 'a\nb')).toContain('+2');
    expect(diffStat('igual', 'igual')).toBe('+0 −0 linhas (1 → 1)');
  });
});
