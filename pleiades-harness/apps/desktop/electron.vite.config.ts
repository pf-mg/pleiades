import { createRequire } from 'node:module';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig, externalizeDepsPlugin } from 'electron-vite';
import react from '@vitejs/plugin-react';

const { version } = createRequire(import.meta.url)('./package.json') as { version: string };

const dir = fileURLToPath(new URL('.', import.meta.url));
const pkg = (name: string) => resolve(dir, `../../packages/${name}/src/index.ts`);
const mod = (name: string, file: string) => resolve(dir, `../../packages/${name}/src/${file}.ts`);

const alias = {
  '@pleiades/core/ollama': mod('core', 'ollama'),
  '@pleiades/core/openai-compat': mod('core', 'openai-compat'),
  '@pleiades/core/server': mod('core', 'server'),
  '@pleiades/project-store/json-store': mod('project-store', 'json-store'),
  '@pleiades/project-store/fs-workspace': mod('project-store', 'fs-workspace'),
  '@pleiades/project-store/git': mod('project-store', 'git'),
  '@pleiades/project-store/settings': mod('project-store', 'settings'),
  '@pleiades/project-store/tool-requirements': mod('project-store', 'tool-requirements'),
  '@pleiades/project-store/system-tools': mod('project-store', 'system-tools'),
  '@pleiades/project-store/resource-bundle': mod('project-store', 'resource-bundle'),
  '@pleiades/project-store/managed-dependencies': mod('project-store', 'managed-dependencies'),
  '@pleiades/project-store/project-bundle': mod('project-store', 'project-bundle'),
  '@pleiades/project-store/project-move': mod('project-store', 'project-move'),
  '@pleiades/contracts': pkg('contracts'),
  '@pleiades/core': pkg('core'),
  '@pleiades/harness-adapter': pkg('harness-adapter'),
  '@pleiades/project-store': pkg('project-store'),
  '@renderer': resolve(dir, 'src/renderer'),
  '@shared': resolve(dir, 'src/shared'),
};

export default defineConfig({
  main: {
    plugins: [externalizeDepsPlugin()],
    resolve: { alias },
    build: { rollupOptions: { input: resolve(dir, 'src/main/index.ts') } },
  },
  preload: {
    plugins: [externalizeDepsPlugin()],
    build: {
      rollupOptions: {
        input: {
          index: resolve(dir, 'src/preload/index.ts'),
          // F13 — preload dedicado da "sala de vidro" dos applets (appletHost.ts).
          applet: resolve(dir, 'src/preload/applet.ts'),
        },
      },
    },
  },
  renderer: {
    root: resolve(dir, 'src/renderer'),
    resolve: { alias },
    plugins: [react()],
    // F18 — a aba Atualizações mostra a versão instalada do app (que não se atualiza sozinho).
    define: { __APP_VERSION__: JSON.stringify(version) },
    build: { rollupOptions: { input: resolve(dir, 'src/renderer/index.html') } },
  },
});
