import { createHash } from 'node:crypto';
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { gzipSync } from 'node:zlib';
import { afterEach, describe, expect, it } from 'vitest';
import { buildZip } from './zip';
import { ManagedDependencyManager } from './managed-dependencies';

const roots: string[] = [];
afterEach(() => {
  for (const root of roots.splice(0)) rmSync(root, { recursive: true, force: true });
});

function fixture(opts: { sha?: string; platforms?: string[] } = {}) {
  const root = mkdtempSync(join(tmpdir(), 'pleiades-pack-'));
  roots.push(root);
  const bundle = join(root, 'bundle');
  const data = join(root, 'data');
  mkdirSync(bundle);
  const zip = buildZip([{ path: 'bin/yr', data: Buffer.from('#!/bin/sh\necho ok\n') }]);
  const sha = opts.sha ?? createHash('sha256').update(zip).digest('hex');
  const artifacts = Object.fromEntries((opts.platforms ?? ['test-arm64']).map((key) => [key, {
    url: 'https://example.test/yr.zip', sha256: sha, format: 'zip', size_bytes: zip.length,
  }]));
  writeFileSync(join(bundle, 'pack.json'), JSON.stringify({
    format: 'pleiades-managed-pack', version: 2, id: 'cyber-full', name: 'Cyber Full',
    package_version: '1.0.0', dependencies: [{
      id: 'yara-x', title: 'YARA-X', version: '1.0.0', license: 'BSD-3-Clause',
      required: true, artifacts, executables: { yr: 'bin/yr' },
    }],
  }));
  const responseBody = (): ArrayBuffer => Uint8Array.from(zip).buffer;
  const fakeFetch = (async () => new Response(responseBody(), { status: 200 })) as typeof fetch;
  return { root, bundle, data, zip, fakeFetch };
}

function tarGz(name: string, data: Buffer): Buffer {
  const header = Buffer.alloc(512);
  header.write(name, 0, 100, 'utf8');
  header.write('0000755\0', 100, 8, 'ascii');
  header.write('0000000\0', 108, 8, 'ascii');
  header.write('0000000\0', 116, 8, 'ascii');
  header.write(`${data.length.toString(8).padStart(11, '0')}\0`, 124, 12, 'ascii');
  header.write('00000000000\0', 136, 12, 'ascii');
  header.fill(0x20, 148, 156);
  header[156] = '0'.charCodeAt(0);
  header.write('ustar\0', 257, 6, 'ascii');
  const sum = header.reduce((value, byte) => value + byte, 0);
  header.write(`${sum.toString(8).padStart(6, '0')}\0 `, 148, 8, 'ascii');
  const padding = Buffer.alloc((512 - (data.length % 512)) % 512);
  return gzipSync(Buffer.concat([header, data, padding, Buffer.alloc(1024)]));
}

describe('ManagedDependencyManager', () => {
  it('preview não baixa; import verifica, ativa e reutiliza o cache', async () => {
    const f = fixture();
    let calls = 0;
    const manager = new ManagedDependencyManager(f.data, (async () => {
      calls += 1;
      return new Response(Uint8Array.from(f.zip).buffer, { status: 200 });
    }) as typeof fetch, 'test-arm64');

    expect(manager.preview(f.bundle)?.dependencies[0]?.state).toBe('download_required');
    expect(calls).toBe(0);
    expect((await manager.installAndActivate(f.bundle, 'ws_test'))[0]?.status).toBe('installed');
    expect(calls).toBe(1);
    const executable = manager.resolveExecutable('ws_test', 'yara-x', 'yr');
    expect(executable).not.toBeNull();
    expect(readFileSync(executable!, 'utf8')).toContain('echo ok');
    expect(manager.preview(f.bundle)?.dependencies[0]?.state).toBe('installed');
    expect((await manager.installAndActivate(f.bundle, 'ws_test'))[0]?.status).toBe('reused');
    expect(calls).toBe(1);
  });

  it('rejeita hash divergente sem ativar o pack', async () => {
    const f = fixture({ sha: '0'.repeat(64) });
    const manager = new ManagedDependencyManager(f.data, f.fakeFetch, 'test-arm64');
    await expect(manager.installAndActivate(f.bundle, 'ws_test')).rejects.toThrow('SHA-256 divergente');
    expect(manager.resolveExecutable('ws_test', 'yara-x', 'yr')).toBeNull();
  });

  it('bloqueia dependência obrigatória sem artefato para a plataforma', async () => {
    const f = fixture({ platforms: ['linux-x64'] });
    const manager = new ManagedDependencyManager(f.data, f.fakeFetch, 'darwin-arm64');
    expect(manager.preview(f.bundle)?.dependencies[0]?.state).toBe('unsupported');
    await expect(manager.installAndActivate(f.bundle, 'ws_test')).rejects.toThrow('Nada foi instalado');
  });

  it('extrai tar.gz verificado sem depender do tar do sistema', async () => {
    const root = mkdtempSync(join(tmpdir(), 'pleiades-pack-tar-'));
    roots.push(root);
    const bundle = join(root, 'bundle');
    mkdirSync(bundle);
    const archive = tarGz('yr', Buffer.from('#!/bin/sh\necho tar-ok\n'));
    writeFileSync(join(bundle, 'pack.json'), JSON.stringify({
      format: 'pleiades-managed-pack', version: 2, id: 'tar-pack', name: 'Tar Pack', package_version: '1',
      dependencies: [{ id: 'yr', title: 'YR', version: '1', license: 'BSD-3-Clause', required: true,
        artifacts: { any: { url: 'https://example.test/yr.tar.gz', sha256: createHash('sha256').update(archive).digest('hex'), format: 'tar_gz' } },
        executables: { yr: 'yr' } }],
    }));
    const manager = new ManagedDependencyManager(join(root, 'data'), (async () =>
      new Response(Uint8Array.from(archive).buffer, { status: 200 })) as typeof fetch, 'test-arm64');
    await manager.installAndActivate(bundle, 'ws');
    expect(readFileSync(manager.resolveExecutable('ws', 'yr', 'yr')!, 'utf8')).toContain('tar-ok');
  });
});
