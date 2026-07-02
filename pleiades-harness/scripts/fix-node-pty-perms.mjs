/**
 * npm às vezes remove o bit de execução do spawn-helper dos prebuilds do node-pty
 * (macOS), o que faz o PTY do terminal de login falhar com "posix_spawnp failed".
 * Restaura o bit após cada install. Best-effort e no-op fora do macOS/Linux.
 */
import { chmodSync, readdirSync, statSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

if (process.platform !== 'win32') {
  const root = join(dirname(fileURLToPath(import.meta.url)), '..');
  const prebuilds = join(root, 'node_modules', 'node-pty', 'prebuilds');
  try {
    for (const dir of readdirSync(prebuilds)) {
      const helper = join(prebuilds, dir, 'spawn-helper');
      try {
        const mode = statSync(helper).mode;
        if (!(mode & 0o111)) {
          chmodSync(helper, mode | 0o755);
          console.log(`fix-node-pty-perms: +x em ${helper}`);
        }
      } catch {
        /* sem spawn-helper nessa plataforma — ok */
      }
    }
  } catch {
    /* node-pty ausente — ok */
  }
}
