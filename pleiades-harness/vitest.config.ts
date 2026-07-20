import { defineConfig } from 'vitest/config';

export default defineConfig({
  test: {
    include: ['packages/*/src/**/*.test.ts', 'apps/desktop/src/**/*.test.ts', 'apps/desktop/resources/**/*.test.mjs', 'docs/examples/tools/**/*.test.mjs'],
  },
  resolve: {
    alias: {
      '@pleiades/contracts': new URL('./packages/contracts/src/index.ts', import.meta.url).pathname,
    },
  },
});
