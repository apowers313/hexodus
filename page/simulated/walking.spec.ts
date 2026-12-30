// The page with the real guard, walking, web, lidar and camera program. Every test leaves the robot lying, without a stop.
import { expect } from '@playwright/test';
import { holdMouse } from '../browser/setup.ts';
import { atRobot, button, goTo, lie, PAGE_ADDRESS, PAGE_PASSWORD, stand, state, test } from './hands.ts';

test('walks, and does not go on without camera or lidar', async ({ page }) => {
  await goTo(page, 'Drive');
  await stand(page);
  await expect(page.locator('.cam img')).toBeVisible();
  await expect(button(page, 'Continuous')).toHaveAttribute('aria-pressed', 'true');
  await page.keyboard.down('w');
  await expect(state(page)).toContainText('Walking forward');
  await atRobot('fault camera-missing');
  await expect(state(page)).toHaveText('Standing');
  await page.keyboard.up('w');
  await atRobot('clear camera-missing');
  await expect(button(page, 'Continuous')).toHaveAttribute('aria-pressed', 'true', { timeout: 30_000 });

  const box = await page.locator('svg.around').boundingBox();
  if (!box) throw new Error();
  const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x - 40, y - 90, { steps: 4 });
  await expect(state(page)).toContainText('Walking');
  await atRobot('fault lidar-silent');
  await expect(state(page)).toHaveText('Standing');
  await page.mouse.up();
  await atRobot('clear lidar-silent');
  await lie(page);
});

test('Stop wins over clearing the stop before it', async ({ page }) => {
  await goTo(page, 'Drive');
  await stand(page);
  await holdMouse(page, 'Turn left');
  await expect(state(page)).toContainText('Turning left');
  await page.keyboard.press('Escape');
  await page.mouse.up();
  await expect(state(page)).toHaveText('Stopped');
  await page.waitForTimeout(600); // what opens under the mouse is dead for half a second
  // both presses in one moment, so that the second one is on its way before the first is answered
  await page.evaluate(() => {
    const clear = [...document.querySelectorAll('button')].find((b) => b.textContent === 'Clear stop');
    clear?.click();
    document.querySelector<HTMLElement>('#stop')?.click();
  });
  const said: string[] = [];
  for (let i = 0; i < 30; i++) {
    said.push(...(await page.locator('.toast').allInnerTexts()));
    await page.waitForTimeout(30);
  }
  expect(said).toEqual([]);
  await expect(state(page)).toHaveText('Stopped');
  await page.waitForTimeout(600);
  await button(page, 'Clear stop').click();
  await expect(page.getByText('Stop cleared').first()).toBeVisible();
  await expect(state(page)).toHaveText('Standing');
  await lie(page);
});

test('a second window learns who has control', async ({ page, browser }) => {
  await stand(page);
  const context = await browser.newContext();
  const second = await context.newPage();
  await second.goto(PAGE_ADDRESS);
  await second.getByLabel('Password').fill(PAGE_PASSWORD);
  await second.keyboard.press('Enter');
  await button(second, 'Continue').click();
  await expect(second.getByText('Another window is in control')).toBeVisible();
  await button(second, 'Take control').click();
  await expect(page.getByText('Another window is in control')).toBeVisible();
  await lie(second);
  await context.close();
});
