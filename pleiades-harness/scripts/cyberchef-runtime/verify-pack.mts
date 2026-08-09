#!/usr/bin/env node
import { createHash } from 'node:crypto';
import { mkdtempSync, mkdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { basename, join, resolve } from 'node:path';
import { ManagedDependencyManager } from '../../packages/project-store/src/managed-dependencies';
import { verifyRuntime } from './verify.mjs';

const artifact = process.argv[2] ? resolve(process.argv[2]) : null;
if (!artifact) {
  process.stderr.write('Uso: npx tsx scripts/cyberchef-runtime/verify-pack.mts <runtime.tar.gz>\n');
  process.exit(2);
}

const bytes = readFileSync(artifact);
const sha256 = createHash('sha256').update(bytes).digest('hex');
const root = mkdtempSync(join(tmpdir(), 'pleiades-cyberchef-pack-'));
const bundle = join(root, 'bundle');
const data = join(root, 'data');
mkdirSync(bundle);

try {
  writeFileSync(join(bundle, 'pack.json'), `${JSON.stringify({
    format: 'pleiades-managed-pack',
    version: 2,
    id: 'cyberchef-runtime-verification',
    name: 'CyberChef Runtime Verification',
    package_version: '1',
    dependencies: [{
      id: 'cyberchef-node',
      title: 'CyberChef Node Runtime',
      version: '11.3.0-pleiades.1',
      license: 'Apache-2.0 AND third-party licenses',
      required: true,
      artifacts: {
        any: {
          url: `https://example.invalid/${basename(artifact)}`,
          sha256,
          format: 'tar_gz',
          size_bytes: statSync(artifact).size,
        },
      },
      executables: { node_entry: 'runtime/node_modules/cyberchef/src/node/index.mjs' },
    }],
  }, null, 2)}\n`);

  const fakeFetch = (async () => new Response(Uint8Array.from(bytes).buffer, { status: 200 })) as typeof fetch;
  const manager = new ManagedDependencyManager(data, fakeFetch, 'verification-any');
  const install = await manager.installAndActivate(bundle, 'ws_verification');
  const entry = manager.resolveExecutable('ws_verification', 'cyberchef-node', 'node_entry');
  if (!entry) throw new Error('Pack v2 instalou o artefato, mas não resolveu a entrada Node.');
  const runtime = await verifyRuntime(entry);
  process.stdout.write(`${JSON.stringify({ install, sha256, size_bytes: bytes.length, entry, ...runtime }, null, 2)}\n`);
} finally {
  rmSync(root, { recursive: true, force: true });
}
