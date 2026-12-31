import { availableParallelism } from 'node:os';
import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: 'browser',
  outputDir: 'node_modules/.playwright',
  reporter: 'list',
  // Each test needs about four cores: its browser with a video, and its robot. With fewer the page is late, and the robot
  // stops for it, as it should.
  workers: Math.max(1, Math.min(6, Math.floor(availableParallelism() / 4))),
  fullyParallel: true,
  forbidOnly: true,
  timeout: 45_000,
  expect: { timeout: 8000 },
  use: { viewport: { width: 1440, height: 856 }, actionTimeout: 8000, serviceWorkers: 'block' },
  projects: [
    { name: 'chromium', use: { browserName: 'chromium' } },
    { name: 'firefox', use: { browserName: 'firefox' } },
    {
      name: 'webkit',
      use: { ...devices['Desktop Safari'], viewport: { width: 1440, height: 856 }, deviceScaleFactor: 1 },
    },
  ],
});
