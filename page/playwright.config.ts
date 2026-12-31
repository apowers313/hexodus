import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: 'browser',
  outputDir: 'node_modules/.playwright',
  reporter: 'list',
  // the robot of each test runs in the same process as the test; more at once would slow its clock
  workers: 6,
  fullyParallel: true,
  forbidOnly: true,
  // These only end a hang, however slow the computer is. No time is what a test proves.
  timeout: 240_000,
  expect: { timeout: 60_000 },
  use: { viewport: { width: 1440, height: 856 }, actionTimeout: 60_000 },
  projects: [
    { name: 'chromium', use: { browserName: 'chromium' } },
    { name: 'firefox', use: { browserName: 'firefox' } },
    {
      name: 'webkit',
      use: { ...devices['Desktop Safari'], viewport: { width: 1440, height: 856 }, deviceScaleFactor: 1 },
    },
  ],
});
