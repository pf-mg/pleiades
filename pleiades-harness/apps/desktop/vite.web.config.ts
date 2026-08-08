import { createRequire } from 'node:module';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const { version } = createRequire(import.meta.url)('./package.json') as { version: string };

/**
 * Browser-preview build of the renderer (no Electron). With no `window.pleiades` bridge
 * present, the renderer falls back to an in-process mock backend — handy for design review
 * and screenshots. `npm run preview:web` from the repo root serves this.
 */
const dir = fileURLToPath(new URL('.', import.meta.url));
const pkg = (name: string) => resolve(dir, `../../packages/${name}/src/index.ts`);

export default defineConfig({
  root: resolve(dir, 'src/renderer'),
  plugins: [react()],
  // F18 — a aba Atualizações mostra a versão instalada do app (que não se atualiza sozinho).
  define: { __APP_VERSION__: JSON.stringify(version) },
  resolve: {
    alias: {
      '@pleiades/contracts': pkg('contracts'),
      '@pleiades/core': pkg('core'),
      '@pleiades/harness-adapter': pkg('harness-adapter'),
      '@pleiades/project-store': pkg('project-store'),
      '@renderer': resolve(dir, 'src/renderer'),
      '@shared': resolve(dir, 'src/shared'),
    },
  },
  optimizeDeps: { include: ['vega-embed', 'vega-lite', 'vega', 'vega-interpreter'] },
  server: { port: Number(process.env.PORT) || 5181, strictPort: false },
  build: { outDir: resolve(dir, 'dist-web'), emptyOutDir: true },
});
