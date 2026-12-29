import { defineConfig, devices } from '@playwright/test';
import path from 'node:path';

/**
 * Playwright configuration.
 *
 * Projects
 *  - api       HTTP-level contract, functional and latency tests (no browser).
 *  - chromium  Desktop Chrome: end-to-end, accessibility, security, visual, performance and AI checks.
 *  - mobile    Pixel 7 emulation for tests tagged @mobile / @mobile-only.
 *  - firefox / webkit  Smoke tests across engines when CROSS_BROWSER=1.
 *
 * Every run writes its artefacts to RUN_DIR (set by the dashboard per run),
 * defaulting to ./reports for local command-line runs.
 */
const BASE_URL = process.env.BASE_URL ?? 'http://127.0.0.1:5300';
const RUN_DIR = path.resolve(process.env.RUN_DIR ?? path.join(import.meta.dirname, '..', 'reports'));
const CI = !!process.env.CI;
const crossBrowser = process.env.CROSS_BROWSER === '1';

export default defineConfig({
  testDir: './specs',
  outputDir: path.join(RUN_DIR, 'artifacts'),
  snapshotPathTemplate: '{testDir}/__screenshots__/{platform}/{projectName}/{arg}{ext}',
  globalSetup: './global-setup.ts',
  fullyParallel: true,
  forbidOnly: CI,
  retries: process.env.RETRIES ? Number(process.env.RETRIES) : CI ? 2 : 1,
  workers: process.env.WORKERS ? Number(process.env.WORKERS) : CI ? 4 : 2,
  timeout: 30_000,
  expect: {
    timeout: 5_000,
    toHaveScreenshot: { maxDiffPixelRatio: 0.01, animations: 'disabled', caret: 'hide' },
  },
  reporter: [
    [CI ? 'dot' : 'list'],
    ['html', { outputFolder: path.join(RUN_DIR, 'html'), open: 'never' }],
    ['json', { outputFile: path.join(RUN_DIR, 'playwright-report.json') }],
    ['junit', { outputFile: path.join(RUN_DIR, 'junit.xml') }],
    ['./reporters/verity-reporter.ts', { outputFile: path.join(RUN_DIR, 'results.json') }],
  ],
  use: {
    baseURL: BASE_URL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
    actionTimeout: 10_000,
    navigationTimeout: 15_000,
    testIdAttribute: 'data-testid',
  },
  projects: [
    { name: 'api', testMatch: /api\/.*\.spec\.ts/ },
    {
      name: 'chromium',
      testIgnore: /api\/.*\.spec\.ts/,
      grepInvert: /@mobile-only/,
      use: { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 800 } },
    },
    {
      name: 'mobile',
      testIgnore: /api\/.*\.spec\.ts/,
      grep: /@mobile/,
      use: { ...devices['Pixel 7'] },
    },
    ...(crossBrowser
      ? [
          { name: 'firefox', testIgnore: /api\/.*\.spec\.ts/, grep: /@smoke/, grepInvert: /@visual/, use: { ...devices['Desktop Firefox'] } },
          { name: 'webkit', testIgnore: /api\/.*\.spec\.ts/, grep: /@smoke/, grepInvert: /@visual/, use: { ...devices['Desktop Safari'] } },
        ]
      : []),
  ],
});
