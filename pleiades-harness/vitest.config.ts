import { defineConfig } from 'vitest/config';

export default defineConfig({
  test: {
    include: ['packages/*/src/**/*.test.ts', 'apps/desktop/src/**/*.test.ts', 'apps/desktop/resources/**/*.test.mjs', 'docs/examples/tools/**/*.test.mjs', 'docs/examples/workspaces/**/tests/**/*.test.mjs'],
  },
  resolve: {
    alias: {
      '@pleiades/contracts': new URL('./packages/contracts/src/index.ts', import.meta.url).pathname,
      // Subcaminhos node-only usados pelo main — espelham os aliases de apps/desktop/tsconfig.json.
      '@pleiades/core/openai-compat': new URL('./packages/core/src/openai-compat.ts', import.meta.url).pathname,
      '@pleiades/core/ollama': new URL('./packages/core/src/ollama.ts', import.meta.url).pathname,
      '@pleiades/core/server': new URL('./packages/core/src/server.ts', import.meta.url).pathname,
      '@pleiades/core': new URL('./packages/core/src/index.ts', import.meta.url).pathname,
      '@pleiades/project-store/settings': new URL('./packages/project-store/src/settings.ts', import.meta.url).pathname,
      '@pleiades/project-store/json-store': new URL('./packages/project-store/src/json-store.ts', import.meta.url).pathname,
      '@pleiades/project-store/fs-workspace': new URL('./packages/project-store/src/fs-workspace.ts', import.meta.url).pathname,
      '@pleiades/project-store/git': new URL('./packages/project-store/src/git.ts', import.meta.url).pathname,
      '@pleiades/project-store/tool-requirements': new URL('./packages/project-store/src/tool-requirements.ts', import.meta.url).pathname,
      '@pleiades/project-store/system-tools': new URL('./packages/project-store/src/system-tools.ts', import.meta.url).pathname,
      '@pleiades/project-store/resource-bundle': new URL('./packages/project-store/src/resource-bundle.ts', import.meta.url).pathname,
      '@pleiades/project-store': new URL('./packages/project-store/src/index.ts', import.meta.url).pathname,
    },
  },
});
