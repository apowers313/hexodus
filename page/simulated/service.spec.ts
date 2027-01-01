// Calibration and updates with the real web program and the real update service.
import { expect } from '@playwright/test';
import { shows } from '../browser/setup.ts';
import { button, lie, PAGE_ADDRESS, stand, test } from './hands.ts';

test('measures what is level, and the programs restart with it', async ({ page }) => {
  await page.goto(`${PAGE_ADDRESS}/settings/level`);
  await page.locator('#stop').click();
  await button(page, 'Set level').click();
  await expect(page.getByText('Level is saved.')).toBeVisible();
  const back = await shows(page, 'Reconnected'); // for a moment only: the robot is stopped, which matters more
  await button(page, 'Restart programs').click();
  await expect.poll(back).toBe(true);
  const clear = button(page, 'Clear stop');
  await expect(clear.or(page.getByRole('switch', { name: 'Standing' })).first()).toBeVisible();
  if (await clear.isVisible()) await clear.click();
  await stand(page);
  await lie(page);
  await page.goto(`${PAGE_ADDRESS}/settings/check`);
  await expect(button(page, 'Calibration In use')).toBeVisible();
});

test('asks the update service, and says what came of it', async ({ page }) => {
  await page.goto(`${PAGE_ADDRESS}/settings/update`);
  await expect(page.getByRole('heading', { name: 'Version 0.4.1' })).toBeVisible();
  await button(page, 'Look for update').click();
  await expect(page.getByRole('alert').filter({ hasText: 'The release page could not be reached.' })).toBeVisible();
  await expect(page.getByText('No newer version.')).toHaveCount(0);
});
