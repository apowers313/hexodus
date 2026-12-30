// Started by robot.py: one simulated robot, and one test after the other on it.
import { defineConfig } from '@playwright/test';
import whole from '../playwright.config.ts';

export default defineConfig({
  ...whole,
  testDir: '.',
  outputDir: '../node_modules/.playwright-simulated',
  workers: 1,
  fullyParallel: false,
  timeout: 100_000,
  expect: { timeout: 15_000 },
});
