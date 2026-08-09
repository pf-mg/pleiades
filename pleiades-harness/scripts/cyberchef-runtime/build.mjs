#!/usr/bin/env node
import { createHash } from 'node:crypto';
import {
  copyFileSync,
  createReadStream,
  createWriteStream,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  renameSync,
  rmSync,
  statSync,
  writeFileSync,
} from 'node:fs';
import { tmpdir } from 'node:os';
import { basename, dirname, join, relative, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { once } from 'node:events';
import { spawnSync } from 'node:child_process';
import { createGzip } from 'node:zlib';
import { verifyRuntime } from './verify.mjs';

const CYBERCHEF_VERSION = '11.3.0';
const RUNTIME_VERSION = `${CYBERCHEF_VERSION}-pleiades.1`;
const scriptDir = dirname(fileURLToPath(import.meta.url));

function argument(name) {
  const index = process.argv.indexOf(name);
  return index >= 0 ? process.argv[index + 1] : undefined;
}

function run(command, args, cwd) {
  const result = spawnSync(command, args, { cwd, stdio: 'inherit', env: process.env });
  if (result.error) throw result.error;
  if (result.status !== 0) throw new Error(`${command} terminou com exit ${result.status ?? 'desconhecido'}.`);
}

function walkFiles(root) {
  const files = [];
  const walk = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const full = join(dir, entry.name);
      if (entry.isSymbolicLink()) continue;
      if (entry.isDirectory()) walk(full);
      else if (entry.isFile()) files.push(full);
    }
  };
  walk(root);
  return files.sort((a, b) => relative(root, a).localeCompare(relative(root, b), 'en'));
}

function patchCryptoApi(runtimeRoot) {
  const sourceRoot = join(runtimeRoot, 'node_modules', 'crypto-api', 'src');
  let changed = 0;
  for (const file of walkFiles(sourceRoot)) {
    if (!file.endsWith('.mjs')) continue;
    const before = readFileSync(file, 'utf8');
    const after = before.replace(/from "(\.[^"]*)";/g, (match, specifier) =>
      specifier.endsWith('.mjs') ? match : `from "${specifier}.mjs";`);
    if (after !== before) {
      writeFileSync(file, after, 'utf8');
      changed += 1;
    }
  }
  if (changed === 0) throw new Error('Patch crypto-api não encontrou imports a corrigir.');
  return changed;
}

function patchYamlImport(runtimeRoot) {
  const file = join(runtimeRoot, 'node_modules', 'cyberchef', 'src', 'core', 'operations', 'YAMLToJSON.mjs');
  const before = readFileSync(file, 'utf8');
  const expected = 'import jsYaml from "js-yaml";';
  if (!before.includes(expected)) throw new Error('Import esperado de js-yaml não foi encontrado.');
  writeFileSync(file, before.replace(expected, 'import * as jsYaml from "js-yaml";'), 'utf8');
}

function pruneRuntime(runtimeRoot) {
  const cyberchefRoot = join(runtimeRoot, 'node_modules', 'cyberchef');
  for (const rel of [
    'tests', 'src/web', '.devcontainer', '.dockerignore', '.editorconfig', '.gitattributes',
    '.nvmrc', 'Dockerfile', 'nightwatch.json', 'postcss.config.js', 'webpack.config.js',
    'babel.config.js', 'Gruntfile.js', 'AGENTS.md', 'CONTRIBUTING.md', 'CODE_OF_CONDUCT.md',
  ]) rmSync(join(cyberchefRoot, rel), { recursive: true, force: true });
  for (const rel of ['node_modules/.bin', 'node_modules/cyberchef/node_modules/.bin']) {
    rmSync(join(runtimeRoot, rel), { recursive: true, force: true });
  }

  // Alguns pacotes publicados no npm carregam snapshots usados apenas por suas suítes.
  // Além de desperdiçarem dezenas de MB, certos nomes excedem os limites do USTAR que o
  // extrator mínimo e seguro do Pack v2 aceita. Não removemos `src`: há dependências que
  // publicam o runtime ali.
  const pruneTestArtifacts = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      if (!entry.isDirectory()) continue;
      const full = join(dir, entry.name);
      if (['__image_snapshots__', '__snapshots__'].includes(entry.name)) {
        rmSync(full, { recursive: true, force: true });
      } else {
        pruneTestArtifacts(full);
      }
    }
  };
  pruneTestArtifacts(join(runtimeRoot, 'node_modules'));
}

function packageInventory(runtimeRoot) {
  const modulesRoot = join(runtimeRoot, 'node_modules');
  const packages = [];
  for (const file of walkFiles(modulesRoot)) {
    if (basename(file) !== 'package.json') continue;
    try {
      const value = JSON.parse(readFileSync(file, 'utf8'));
      if (typeof value.name !== 'string' || typeof value.version !== 'string') continue;
      packages.push({
        name: value.name,
        version: value.version,
        license: typeof value.license === 'string' ? value.license : null,
      });
    } catch {
      // package.json auxiliar ou deliberadamente não JSON; não é uma unidade npm.
    }
  }
  return packages.sort((a, b) => `${a.name}@${a.version}`.localeCompare(`${b.name}@${b.version}`, 'en'));
}

function octal(value, width) {
  const encoded = value.toString(8);
  if (encoded.length > width - 1) throw new Error(`Valor TAR excede campo octal: ${value}`);
  return `${encoded.padStart(width - 1, '0')}\0`;
}

function tarPath(rel) {
  const normalized = rel.split(sep).join('/');
  if (Buffer.byteLength(normalized) <= 100) return { name: normalized, prefix: '' };
  const slash = normalized.lastIndexOf('/');
  const name = normalized.slice(slash + 1);
  const prefix = normalized.slice(0, slash);
  if (Buffer.byteLength(name) > 100 || Buffer.byteLength(prefix) > 155) {
    throw new Error(`Caminho longo demais para USTAR: ${normalized}`);
  }
  return { name, prefix };
}

function put(buffer, offset, length, value) {
  const bytes = Buffer.from(value, 'utf8');
  if (bytes.length > length) throw new Error(`Campo TAR excede ${length} bytes: ${value}`);
  bytes.copy(buffer, offset);
}

function tarHeader(rel, size) {
  const header = Buffer.alloc(512);
  const path = tarPath(rel);
  put(header, 0, 100, path.name);
  put(header, 100, 8, octal(0o644, 8));
  put(header, 108, 8, octal(0, 8));
  put(header, 116, 8, octal(0, 8));
  put(header, 124, 12, octal(size, 12));
  put(header, 136, 12, octal(0, 12));
  header.fill(0x20, 148, 156);
  header[156] = '0'.charCodeAt(0);
  put(header, 257, 6, 'ustar\0');
  put(header, 263, 2, '00');
  put(header, 345, 155, path.prefix);
  const checksum = header.reduce((sum, byte) => sum + byte, 0);
  put(header, 148, 8, `${checksum.toString(8).padStart(6, '0')}\0 `);
  return header;
}

async function writeChunk(stream, chunk) {
  if (!stream.write(chunk)) await once(stream, 'drain');
}

async function createDeterministicArchive(sourceRoot, output) {
  mkdirSync(dirname(output), { recursive: true });
  const target = createWriteStream(output, { mode: 0o644 });
  const gzip = createGzip({ level: 9, mtime: 0 });
  gzip.pipe(target);
  for (const file of walkFiles(sourceRoot)) {
    const rel = `runtime/${relative(sourceRoot, file).split(sep).join('/')}`;
    const size = statSync(file).size;
    await writeChunk(gzip, tarHeader(rel, size));
    for await (const chunk of createReadStream(file)) await writeChunk(gzip, chunk);
    const padding = (512 - size % 512) % 512;
    if (padding) await writeChunk(gzip, Buffer.alloc(padding));
  }
  await writeChunk(gzip, Buffer.alloc(1024));
  gzip.end();
  await once(target, 'close');
}

async function hashFile(file) {
  const hash = createHash('sha256');
  for await (const chunk of createReadStream(file)) hash.update(chunk);
  return hash.digest('hex');
}

async function main() {
  const nodeMajor = Number.parseInt(process.versions.node.split('.')[0] ?? '0', 10);
  if (nodeMajor !== 24) {
    throw new Error(`Este runtime é construído de modo suportado com Node 24; recebido ${process.versions.node}.`);
  }
  const output = resolve(argument('--output') ?? join(process.cwd(), 'dist', `cyberchef-node-runtime-${RUNTIME_VERSION}.tar.gz`));
  const outputTemp = `${output}.${process.pid}.tmp`;
  const keepStaging = process.argv.includes('--keep-staging');
  if (existsSync(output)) throw new Error(`Saída já existe; preserve ou remova explicitamente: ${output}`);
  const staging = mkdtempSync(join(tmpdir(), 'pleiades-cyberchef-runtime-'));
  const runtimeRoot = join(staging, 'payload');
  try {
    mkdirSync(runtimeRoot, { recursive: true });
    copyFileSync(join(scriptDir, 'package.json'), join(runtimeRoot, 'package.json'));
    copyFileSync(join(scriptDir, 'package-lock.json'), join(runtimeRoot, 'package-lock.json'));
    run('npm', ['ci', '--omit=dev', '--ignore-scripts', '--no-audit', '--no-fund'], runtimeRoot);
    const cryptoApiFilesPatched = patchCryptoApi(runtimeRoot);
    patchYamlImport(runtimeRoot);
    pruneRuntime(runtimeRoot);
    const entry = join(runtimeRoot, 'node_modules', 'cyberchef', 'src', 'node', 'index.mjs');
    const verification = await verifyRuntime(entry);
    const packages = packageInventory(runtimeRoot);
    writeFileSync(
      join(runtimeRoot, 'THIRD_PARTY_PACKAGES.json'),
      `${JSON.stringify({ generated_from: 'package-lock.json', packages }, null, 2)}\n`,
      'utf8',
    );
    const metadata = {
      format: 'pleiades-cyberchef-node-runtime',
      version: 1,
      runtime_version: RUNTIME_VERSION,
      cyberchef_version: CYBERCHEF_VERSION,
      node_major: 24,
      entry: 'runtime/node_modules/cyberchef/src/node/index.mjs',
      source_lock: 'runtime/package-lock.json',
      install_scripts_ran: false,
      patches: ['crypto-api-relative-import-extensions', 'js-yaml-esm-namespace-import'],
      crypto_api_files_patched: cryptoApiFilesPatched,
      third_party_package_count: packages.length,
      ...verification,
    };
    writeFileSync(join(runtimeRoot, 'pleiades-runtime.json'), `${JSON.stringify(metadata, null, 2)}\n`, 'utf8');
    await createDeterministicArchive(runtimeRoot, outputTemp);
    renameSync(outputTemp, output);
    const result = {
      ...metadata,
      artifact: basename(output),
      sha256: await hashFile(output),
      size_bytes: statSync(output).size,
    };
    writeFileSync(`${output}.json`, `${JSON.stringify(result, null, 2)}\n`, 'utf8');
    process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
  } finally {
    rmSync(outputTemp, { force: true });
    if (keepStaging) process.stderr.write(`Staging preservado para diagnóstico: ${staging}\n`);
    else rmSync(staging, { recursive: true, force: true });
  }
}

main().catch((error) => {
  process.stderr.write(`${error instanceof Error ? error.stack ?? error.message : String(error)}\n`);
  process.exitCode = 1;
});
