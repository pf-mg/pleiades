import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig, externalizeDepsPlugin } from 'electron-vite';
import react from '@vitejs/plugin-react';

const dir = fileURLToPath(new URL('.', import.meta.url));
const pkg = (name: string) => resolve(dir, `../../packages/${name}/src/index.ts`);

const alias = {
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
    build: { rollupOptions: { input: resolve(dir, 'src/preload/index.ts') } },
  },
  renderer: {
    root: resolve(dir, 'src/renderer'),
    resolve: { alias },
    plugins: [react()],
    build: { rollupOptions: { input: resolve(dir, 'src/renderer/index.html') } },
  },
});
