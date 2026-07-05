/**
 * electron-builder afterPack hook.
 *
 * node-pty's `spawn-helper` (darwin/linux) must be executable, but npm extraction can strip
 * the exec bit from the prebuild — which makes pty.spawn fail with `posix_spawnp failed`.
 * Restore +x on every spawn-helper inside the packaged app's unpacked node_modules.
 *
 * F4: also validate that the DuckDB native binding (@duckdb/node-bindings-<plat>/duckdb.node)
 * landed in the unpacked node_modules — a broken pack would only surface at query time
 * (aceite F4 §9). We only warn: the packaged smoke test is the real gate.
 */
const { chmodSync, existsSync, readdirSync, statSync } = require('node:fs');
const { join } = require('node:path');

exports.default = async function afterPack(context) {
  const root = context.appOutDir;
  for (const helper of findSpawnHelpers(root)) {
    try {
      chmodSync(helper, 0o755);
      console.log(`[afterPack] chmod +x ${helper}`);
    } catch (err) {
      console.warn(`[afterPack] could not chmod ${helper}: ${err.message}`);
    }
  }

  const duckdbNative = findDuckdbNativeModule(root);
  if (duckdbNative) {
    console.log(`[afterPack] DuckDB native binding OK: ${duckdbNative}`);
  } else {
    console.warn('[afterPack] AVISO: duckdb.node não encontrado no app empacotado — a análise de dados (F4) falhará em runtime.');
  }
};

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
      if (e.name === 'node_modules' || e.name === '@duckdb' || e.name.includes('duckdb') || e.name === 'app.asar.unpacked' || e.name === 'Resources' || e.name === 'Contents') {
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
      if (e.name === 'node_modules' || e.name.includes('pty') || e.name === 'prebuilds' || e.name.startsWith('darwin') || e.name.startsWith('linux') || full.includes('node-pty')) {
        findSpawnHelpers(full, found);
      }
    } else if (e.name === 'spawn-helper' && existsSync(full) && statSync(full).isFile()) {
      found.push(full);
    }
  }
  return found;
}
