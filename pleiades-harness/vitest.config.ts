import { defineConfig } from 'vitest/config';

export default defineConfig({
  test: {
    include: ['packages/*/src/**/*.test.ts'],
  },
  resolve: {
    alias: {
      '@pleiades/contracts': new URL('./packages/contracts/src/index.ts', import.meta.url).pathname,
    },
  },
});
