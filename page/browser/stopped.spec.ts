// The way on after a stop, wherever the person goes. All that the robot can say of itself meanwhile: tests/stopped.test.ts.
import type { Page } from '@playwright/test';
import { clearable, expect, goTo, keepStanding, middle, test } from './setup.ts';

const PATHS = ['/', '/camera', '/media', '/servos', '/servos/gripper', '/servos/rm_lower', '/lidar', '/sensors', '/computer', '/logs', '/logs/active', '/logs/faults', '/logs/stops', '/logs/all', '/settings', '/settings/update', '/nothing']; // prettier-ignore
const clear = (page: Page) => page.locator('.msg').getByRole('button', { name: 'Clear stop' });
const details = (page: Page) => page.getByRole('button', { name: 'Details', exact: true });

test('"Clear stop" and "Details" are on every screen, also after going there and a reload', async ({
  page,
  open,
  server,
}) => {
  await open('/', 'standing');
  await keepStanding(page);
  await page.locator('#stop').click();
  await expect(clear(page)).toHaveCount(1);
  await expect(page.locator('.panel')).toHaveCount(0); // who pressed STOP knows why
  for (const name of ['Sensors', 'Logs', 'Settings', 'Home']) {
    await goTo(page, name);
    await expect(clear(page)).toBeVisible();
    await expect(clear(page)).toHaveCount(1);
  }
  await page.goBack();
  await expect(clear(page)).toBeVisible();
  for (const path of PATHS) {
    await page.goto(server.url + path);
    await expect(clear(page), path).toBeVisible();
    await details(page).click();
    await expect(page.locator('.panel'), path).toContainText('The motors hold the robot in place.');
    await expect(clear(page), path).toHaveCount(1);
  }
  await clear(page).click();
  await expect.poll(() => server.robot.status).toBe('ready');
});
for (const [width, height] of [
  [1440, 900],
  [844, 390],
  [390, 844],
] as const)
  test(`a hurried second press clears nothing, at ${width} x ${height}`, async ({ page, open, server }) => {
    await page.setViewportSize({ width, height });
    await open('/', 'standing');
    await keepStanding(page);
    const stop = await middle(page, 'Stop');
    // pressed by the page itself in the moment in which it appears: certainly in its first second
    await page.evaluate(() => {
      const watch = new MutationObserver(() => {
        const button = document.querySelector<HTMLElement>('.msg .act');
        if (!button) return;
        watch.disconnect();
        button.click();
        document.body.dataset['hurried'] = 'yes';
      });
      watch.observe(document.body, { subtree: true, childList: true });
    });
    await page.mouse.click(...stop);
    await expect(page.locator('body')).toHaveAttribute('data-hurried', 'yes');
    await page.mouse.click(stop[0], 48 + 16); // just under STOP
    await page.waitForTimeout(300);
    expect(server.robot.status).toBe('stopped');
    await expect(page.locator('.toast')).toHaveCount(0); // the strip and the line say it
    const box = await clear(page).boundingBox();
    expect(box?.x).toBeLessThan(20);
    expect((box?.x ?? 0) + (box?.width ?? 0)).toBeLessThan(stop[0] - 100);
    await clear(page).click(); // waits until it is not dimmed
    await expect.poll(() => server.robot.status).toBe('ready');
  });
test('"Clear stop" comes back with the connection', async ({ page, open, server }) => {
  await open('/computer', 'stopped');
  await expect(clear(page)).toBeVisible();
  server.dark = true;
  server.cut();
  await expect(page.locator('.msg')).toContainText(/Connection lost \d+ s ago/);
  await expect(page.locator('.bar .st')).toContainText(/Last contact \d+ s ago/);
  // no old reading stands as if it were live, and a press tells it with its age
  await expect(page.locator('.bar .bt')).toHaveText('-');
  await expect(page.locator('.bar .ht')).toContainText('-');
  await page.locator('.bar .bt').click();
  await expect(page.getByRole('dialog')).toContainText(/Last reading\d+%.*Updated.* s ago/);
  server.dark = false;
  await clear(page).click();
  await expect.poll(() => server.robot.status).toBe('ready');
});
test('a stop that cannot be cleared says what to do first, and so does a press on the button', async ({
  page,
  open,
}) => {
  for (const path of ['/computer', '/']) {
    await open(path, 'tilted');
    await expect(page.getByText('Support the body and set it on level ground.')).toBeVisible();
    await expect(clear(page)).toHaveClass(/off/);
    await expect(clear(page)).not.toHaveClass(/rests/);
    await clear(page).dispatchEvent('click');
    await expect(page.locator('.toast')).toHaveText('The robot is tilted. Set it on level ground first.');
  }
});
test('a stop made while this page or another window drives is cleared from either', async ({ page, open, server }) => {
  await open('/', 'other');
  await expect(page.locator('.next')).toContainText('Laptop is in control.');
  server.robot.latch({ kind: 'page', name: 'Laptop' }, 'stop_button');
  await clearable(page);
  await clear(page).click();
  await expect.poll(() => server.robot.status).toBe('ready');
  await expect(page.getByRole('button', { name: 'Walk forward' })).toBeVisible();
});
