import { availableParallelism } from 'node:os';
import { defineConfig, devices } from '@playwright/test';
import { HANG } from './hang.ts';

// Firefox has WebGL only with a display, so tools/check gives it one. WebKit loses keys and clicks when several of it
// share a display, so the others get none.
const launchOptions = { env: { ...process.env, DISPLAY: undefined } };

export default defineConfig({
  testDir: 'browser',
  outputDir: 'node_modules/.playwright',
  reporter: 'list',
  // Only for speed: a browser with a video and its robot keep about four cores busy. No test fails with fewer.
  workers: Math.max(1, Math.min(6, Math.floor(availableParallelism() / 4))),
  fullyParallel: true,
  forbidOnly: true,
  timeout: HANG,
  expect: { timeout: 0 },
  use: { viewport: { width: 1440, height: 856 }, serviceWorkers: 'block' },
  projects: [
    { name: 'chromium', use: { browserName: 'chromium', launchOptions } },
    { name: 'firefox', use: { browserName: 'firefox' } },
    {
      name: 'webkit',
      use: {
        ...devices['Desktop Safari'],
        viewport: { width: 1440, height: 856 },
        deviceScaleFactor: 1,
        launchOptions,
      },
    },
  ],
});
