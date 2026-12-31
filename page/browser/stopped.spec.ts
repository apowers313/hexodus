// The way on after a stop, wherever the person goes. All that the robot can say of itself meanwhile: tests/stopped.test.ts.
import type { Page } from '@playwright/test';
import { expect, keepStanding, test } from './setup.ts';

const PATHS = ['/', '/drive', '/camera', '/arm', '/arm/gripper', '/legs', '/legs/rm_lower', '/lidar', '/sensors', '/media', '/faults', '/log', '/settings', '/settings/update', '/computer', '/nothing']; // prettier-ignore
const clear = (page: Page) => page.getByRole('button', { name: 'Clear stop', exact: true });
/** What opens under the mouse is dead for half a second. */
const press = async (page: Page) => {
  await page.waitForTimeout(600);
  await clear(page).click();
};

test('"Clear stop" is on every screen, also after going there, a reload and closing the details', async ({
  page,
  open,
  server,
}) => {
  await open('/drive', 'standing');
  await keepStanding(page);
  await page.locator('#stop').click();
  await expect(clear(page)).toHaveCount(1);
  for (const name of ['Computer', 'Sensors', 'Log', 'Settings', 'Home']) {
    if (name === 'Computer') await page.getByRole('button', { name: /Hide details$/ }).click();
    else await page.getByRole('navigation', { name: 'Screens' }).getByText(name, { exact: true }).click();
    await expect(clear(page)).toBeVisible();
    await expect(clear(page)).toHaveCount(1);
  }
  await page.goBack();
  await expect(clear(page)).toBeVisible();
  for (const path of PATHS) {
    await page.goto(server.url + path);
    await expect(clear(page), path).toBeVisible();
    await expect(clear(page), path).toHaveCount(1);
  }
  await press(page);
  await expect.poll(() => server.robot.status).toBe('ready');
});
test('"Clear stop" comes back with the connection', async ({ page, open, server }) => {
  await open('/computer', 'stopped');
  await expect(clear(page)).toBeVisible();
  server.dark = true;
  server.cut();
  await expect(page.getByText('Connection lost').first()).toBeVisible();
  server.dark = false;
  await expect(clear(page)).toBeVisible();
  await press(page);
  await expect.poll(() => server.robot.status).toBe('ready');
});
test('what must be done before clearing stays in sight', async ({ page, open }) => {
  for (const path of ['/computer', '/drive']) {
    await open(path, 'tilted');
    await expect(page.getByText('Support the body and set it on level ground.')).toBeVisible();
    await expect(clear(page)).toHaveCount(0);
  }
});
test('a stop made while this page or another window drives is cleared from either', async ({ page, open, server }) => {
  await open('/drive', 'other');
  await expect(page.locator('.next')).toContainText('Laptop is driving');
  server.robot.latch({ kind: 'page', name: 'Laptop' }, 'stop_button');
  await press(page);
  await expect.poll(() => server.robot.status).toBe('ready');
  await expect(page.getByRole('button', { name: 'Walk forward' })).toBeVisible();
});
