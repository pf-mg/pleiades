/**
 * electron-builder afterPack hook.
 *
 * node-pty's `spawn-helper` (darwin/linux) must be executable, but npm extraction can strip
 * the exec bit from the prebuild — which makes pty.spawn fail with `posix_spawnp failed`.
 * Restore +x on every spawn-helper inside the packaged app's unpacked node_modules.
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
};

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
