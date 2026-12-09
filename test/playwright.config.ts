import { defineConfig, devices } from '@playwright/test';

/**
 * FinAlly E2E + API contract tests.
 *
 * The app is a single-user, single-database system, so every spec runs serially in one
 * worker. `tests/00-fresh-start.spec.ts` sorts first and asserts the seeded state
 * ($10,000 cash, 10 default tickers) — run the suite against a FRESH database
 * (the docker compose stack and `run-e2e.sh local` both guarantee this).
 * Every other spec sets up and cleans up its own state, so it is order independent.
 */
const BASE_URL = process.env.BASE_URL ?? 'http://localhost:8000';
const CI = !!process.env.CI;

export default defineConfig({
  testDir: './tests',
  testMatch: '**/*.spec.ts',
  fullyParallel: false,
  workers: 1,
  forbidOnly: CI,
  retries: CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  outputDir: './test-results',
  reporter: [
    ['list'],
    ['html', { outputFolder: 'playwright-report', open: 'never' }],
    ['junit', { outputFile: 'test-results/junit.xml' }],
  ],
  use: {
    baseURL: BASE_URL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
    actionTimeout: 10_000,
    navigationTimeout: 20_000,
    viewport: { width: 1600, height: 1000 },
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'], viewport: { width: 1600, height: 1000 } },
    },
  ],
});
