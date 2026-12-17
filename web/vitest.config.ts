import { defineConfig } from 'vitest/config'

// The tests cover plain functions and the mock API, so they run in Node with
// no browser and no React plugin. Two test files render components to a string
// (src/lib/events.test.ts and src/features/review/decision.test.ts), which
// needs neither.
export default defineConfig({
  test: { environment: 'node', include: ['src/**/*.test.ts'] },
})
