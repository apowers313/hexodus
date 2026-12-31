import { availableParallelism } from 'node:os';
import { defineConfig, devices } from '@playwright/test';

// Firefox has WebGL only with a display, so tools/check gives it one. WebKit loses keys and clicks when several of it
// share a display, so the others get none.
const launchOptions = { env: { ...process.env, DISPLAY: undefined } };

export default defineConfig({
  testDir: 'browser',
  outputDir: 'node_modules/.playwright',
  reporter: 'list',
  // Each test needs about four cores: its browser with a video, and its robot. With fewer the page is late, and the robot
  // stops for it, as it should.
  workers: Math.max(1, Math.min(6, Math.floor(availableParallelism() / 4))),
  fullyParallel: true,
  forbidOnly: true,
  // These only end a hang, however slow the computer is. No time is what a test proves.
  timeout: 240_000,
  expect: { timeout: 60_000 },
  use: { viewport: { width: 1440, height: 856 }, actionTimeout: 60_000, serviceWorkers: 'block' },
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
