/**
 * electron-builder afterPack hook.
 *
 * node-pty's `spawn-helper` (darwin/linux) must be executable, but npm extraction can strip
 * the exec bit from the prebuild — which makes pty.spawn fail with `posix_spawnp failed`.
 * Restore +x on every spawn-helper inside the packaged app's unpacked node_modules.
 *
 * On macOS 26, posix_spawn rejects the helper when its executable path contains
 * `app.asar.unpacked` (ENOENT even though the file exists). Keep node-pty unpacked, but copy
 * its helper to Resources and patch only the packaged unixTerminal.js to use that path.
 *
 * F4: also validate that the DuckDB native binding (@duckdb/node-bindings-<plat>/duckdb.node)
 * landed in the unpacked node_modules — a broken pack would only surface at query time
 * (aceite F4 §9). We only warn: the packaged smoke test is the real gate.
 */
const { chmodSync, copyFileSync, existsSync, readFileSync, readdirSync, statSync, writeFileSync } = require('node:fs');
const { join, sep } = require('node:path');

exports.default = async function afterPack(context) {
  const root = context.appOutDir;
  const spawnHelpers = findSpawnHelpers(root);
  for (const helper of spawnHelpers) {
    try {
      chmodSync(helper, 0o755);
      console.log(`[afterPack] chmod +x ${helper}`);
    } catch (err) {
      console.warn(`[afterPack] could not chmod ${helper}: ${err.message}`);
    }
  }

  if (context.electronPlatformName === 'darwin') {
    relocateDarwinSpawnHelper(spawnHelpers);
  }

  const duckdbNative = findDuckdbNativeModule(root);
  if (duckdbNative) {
    console.log(`[afterPack] DuckDB native binding OK: ${duckdbNative}`);
  } else {
    console.warn('[afterPack] AVISO: duckdb.node não encontrado no app empacotado — a análise de dados (F4) falhará em runtime.');
  }
};

function relocateDarwinSpawnHelper(spawnHelpers) {
  const releaseSegment = `${sep}build${sep}Release${sep}`;
  const source = spawnHelpers.find((helper) => helper.includes(releaseSegment));
  if (!source) {
    throw new Error('[afterPack] node-pty build/Release/spawn-helper não encontrado para relocação no macOS');
  }

  const nodePtyRoot = source.slice(0, source.indexOf(releaseSegment));
  const appMarker = `.app${sep}`;
  const appEnd = source.indexOf(appMarker);
  if (appEnd < 0) {
    throw new Error(`[afterPack] bundle .app não encontrado no caminho ${source}`);
  }

  const appPath = source.slice(0, appEnd + '.app'.length);
  const target = join(appPath, 'Contents', 'Resources', 'node-pty-spawn-helper');
  copyFileSync(source, target);
  chmodSync(target, 0o755);

  const unixTerminal = join(nodePtyRoot, 'lib', 'unixTerminal.js');
  const marker = "helperPath = helperPath.replace('node_modules.asar', 'node_modules.asar.unpacked');";
  const redirect = [
    marker,
    "if (process.platform === 'darwin' && process.resourcesPath && helperPath.includes('app.asar.unpacked')) {",
    "    helperPath = path.join(process.resourcesPath, 'node-pty-spawn-helper');",
    '}'
  ].join('\n');
  const sourceCode = readFileSync(unixTerminal, 'utf8');
  if (!sourceCode.includes(marker)) {
    throw new Error(`[afterPack] marcador de helperPath não encontrado em ${unixTerminal}`);
  }
  if (!sourceCode.includes("path.join(process.resourcesPath, 'node-pty-spawn-helper')")) {
    writeFileSync(unixTerminal, sourceCode.replace(marker, redirect));
  }
  console.log(`[afterPack] node-pty helper relocated: ${target}`);
}

function findDuckdbNativeModule(dir, depth = 0) {
  if (depth > 12) return null;
  let entries;
  try {
    entries = readdirSync(dir, { withFileTypes: true });
  } catch {
    return null;
  }
  for (const e of entries) {
    const full = join(dir, e.name);
    if (e.isFile() && e.name === 'duckdb.node') return full;
    if (e.isDirectory()) {
      // Bounded walk: só desce por caminhos plausíveis do binding.
      if (isPackagedResourcePath(e.name) || e.name === '@duckdb' || e.name.includes('duckdb') || e.name.startsWith('node-bindings')) {
        const hit = findDuckdbNativeModule(full, depth + 1);
        if (hit) return hit;
      }
    }
  }
  return null;
}

function findSpawnHelpers(dir, found = []) {
  let entries;
  try {
    entries = readdirSync(dir, { withFileTypes: true });
  } catch {
    return found;
  }
  for (const e of entries) {
    const full = join(dir, e.name);
    if (e.isDirectory()) {
      // Skip into node-pty/prebuilds and similar; bounded walk avoids huge trees.
      if (isPackagedResourcePath(e.name) || e.name.includes('pty') || e.name === 'prebuilds' || e.name.startsWith('darwin') || e.name.startsWith('linux') || full.includes('node-pty')) {
        findSpawnHelpers(full, found);
      }
    } else if (e.name === 'spawn-helper' && existsSync(full) && statSync(full).isFile()) {
      found.push(full);
    }
  }
  return found;
}

/** Caminho estrutural comum entre appOutDir e os node_modules fora do ASAR. */
function isPackagedResourcePath(name) {
  return name.endsWith('.app') || name === 'Contents' || name === 'Resources' ||
    name === 'app.asar.unpacked' || name === 'node_modules';
}
