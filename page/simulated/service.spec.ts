// Calibration and updates with the real web program and the real update service.
import { expect } from '@playwright/test';
import { atRobot, button, lie, PAGE_ADDRESS, stand, test } from './hands.ts';

test('calibrates, and the programs restart with the new calibration', async ({ page }) => {
  await page.goto(`${PAGE_ADDRESS}/calibration`);
  await button(page, 'Start').click();
  await expect(page.getByText('of 24 measured')).toBeVisible();
  for (const end of ['lower', 'upper']) {
    await atRobot(`turn ${end}`);
    await page.waitForTimeout(2500); // the guard reads the servos of a limp robot one after the other
  }
  await expect(page.getByText('24 of 24 measured')).toBeVisible();
  await button(page, 'Continue').click();
  await atRobot('turn zero');
  await page.waitForTimeout(2500);
  await button(page, 'Set pose').click();
  await button(page, 'Set level').click();
  await expect(page.getByText('The calibration is saved.')).toBeVisible();
  await button(page, 'Restart programs').click();
  await expect(page.getByText('Reconnected').first()).toBeVisible({ timeout: 30_000 });
  const clear = button(page, 'Clear stop');
  const down = button(page, 'Hold to lie down'); // the legs are as the pose for the calibration left them
  await expect(clear.or(down).first()).toBeVisible();
  if (await clear.isVisible()) await clear.click();
  await lie(page);
  await stand(page);
  await lie(page);
  await page.goto(`${PAGE_ADDRESS}/settings/check`);
  await expect(button(page, 'Calibration Complete')).toBeVisible();
});

test('asks the update service, and says what came of it', async ({ page }) => {
  await page.goto(`${PAGE_ADDRESS}/settings/update`);
  await expect(page.getByRole('heading', { name: 'Version 0.4.1' })).toBeVisible();
  await button(page, 'Look for update').click();
  await expect(
    page.getByRole('alert').filter({ hasText: 'This robot has not been told yet how the project signs' }),
  ).toBeVisible();
  await expect(page.getByText('No newer version.')).toHaveCount(0);
});
