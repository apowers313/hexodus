// Calibration and updates with the real web program and the real update service.
import { expect } from '@playwright/test';
import { shows } from '../browser/setup.ts';
import { button, goTo, lie, notes, PAGE_ADDRESS, stand, test } from './hands.ts';

test('measures what is level, and the programs restart with it', async ({ page }) => {
  await page.goto(`${PAGE_ADDRESS}/settings/maintenance`);
  await page.locator('#stop').click();
  await button(page, 'Calibrate').click();
  await expect(page.getByText('Saved. Takes effect after the programs restart')).toBeVisible();
  const back = await shows(page, 'Reconnected'); // for a moment only: the robot is stopped, which matters more
  await button(page, 'Open System').click();
  await button(page, 'Restart programs').click();
  await expect.poll(back).toBe(true);
  const clear = page.locator('.msg').getByRole('button', { name: 'Clear stop' });
  await expect(clear.or(page.locator('.posture')).first()).toBeVisible();
  if (await clear.isVisible()) {
    await clear.click();
    await expect.poll(() => notes(page)).toContain('Stop cleared');
  }
  await goTo(page, 'Home');
  await stand(page);
  await lie(page);
  await page.goto(`${PAGE_ADDRESS}/settings/maintenance`);
  await expect(page.getByRole('row', { name: /^Calibration OK/ })).toBeVisible();
});

test('asks the update service, and says what came of it', async ({ page }) => {
  await page.goto(`${PAGE_ADDRESS}/settings/system`);
  await expect(page.getByRole('region', { name: 'Software' })).toContainText('0.4.1');
  await button(page, 'Check for updates').click();
  await expect(page.getByRole('alert').filter({ hasText: "Couldn't reach the update server." })).toBeVisible();
  await expect(page.getByText('Up to date')).toHaveCount(0);
});
