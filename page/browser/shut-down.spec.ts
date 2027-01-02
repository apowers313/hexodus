// Shutting down: where it is found, the one question, and what the page says until the robot is off.
import type { Page } from '@playwright/test';
import { expect, keepStanding, menuOf, pass, test } from './setup.ts';

const entry = async (page: Page) => (await menuOf(page)).getByRole('button', { name: 'Shut down...' });
const ask = async (page: Page) => (await entry(page)).click();
const dialog = (page: Page) => page.getByRole('dialog');
async function confirm(page: Page, yes: string) {
  await pass(600); // a double click confirms nothing
  await dialog(page).getByRole('button', { name: yes, exact: true }).click();
}

for (const [width, height] of [
  [1440, 900],
  [390, 844],
] as const)
  test(`one that lies is shut down after one question, at ${width} x ${height}`, async ({ page, open, server }) => {
    await page.setViewportSize({ width, height });
    await open('/robot', 'lying');
    const menu = await menuOf(page);
    const entries = menu.getByRole('button');
    await expect(entries.last()).toHaveText('Shut down...');
    const [above, last] = [await entries.nth(5).boundingBox(), await entries.last().boundingBox()];
    expect((last?.y ?? 0) - (above?.y ?? 0) - (above?.height ?? 0)).toBeGreaterThanOrEqual(24);
    await ask(page);
    await expect(dialog(page)).toContainText('somebody has to be at the robot');
    await confirm(page, 'Shut down');
    await expect(page.getByRole('heading')).toHaveText('Shutting down');
    await expect(page.locator('main')).toContainText('Do not turn off the power switch yet.');
    await pass(60_000);
    await expect(page.getByRole('heading')).toHaveText('Shutting down');
    await expect(page.getByText('Connection lost')).toHaveCount(0);
    await pass(40_000);
    await expect(page.getByRole('heading')).toHaveText("Look at the robot's display");
    await expect(page.locator('main')).toContainText('When its display says "Safe to switch off", turn off the'); // silence proves nothing
    await expect(page.locator('main')).toContainText('power switch S1, on the right side of the robot');
    server.dark = false; // somebody turned it on again
    await pass(6000);
    await expect(page.locator('.bar')).toBeVisible();
  });
test('one that stands lies down first, after the same one question', async ({ page, open, server }) => {
  await open('/robot', 'standing');
  await keepStanding(page);
  await ask(page);
  await expect(dialog(page)).toContainText('The robot lies down first.');
  await confirm(page, 'Lie down and shut down');
  await expect.poll(() => server.robot.status).toBe('lying_down');
  expect(server.dark).toBe(false);
  await pass(20_000);
  await expect(page.getByRole('heading')).toHaveText('Shutting down');
  expect(server.robot.state().force).toBe('limp');
  expect(server.dark).toBe(true);
});
test('STOP while it lies down: nothing is shut down, and after it a person looks first', async ({
  page,
  open,
  server,
}) => {
  await open('/robot', 'standing');
  await keepStanding(page);
  await ask(page);
  await confirm(page, 'Lie down and shut down');
  await expect.poll(() => server.robot.status).toBe('lying_down');
  await page.locator('#stop').click();
  await expect(dialog(page)).toContainText('The robot was not shut down');
  await expect(dialog(page)).toContainText('The robot was stopped while it lay down.');
  await dialog(page).getByRole('button', { name: 'Close' }).click();
  await pass(3000); // it holds
  await (await entry(page)).click({ force: true });
  await expect(page.locator('.toast')).toHaveText('Clear the stop first');
  await pass(30_000);
  expect(server.dark).toBe(false);
});
test('a connection that breaks while it lies down shuts nothing down', async ({ page, open, server }) => {
  await open('/robot', 'standing');
  await keepStanding(page);
  await ask(page);
  await confirm(page, 'Lie down and shut down');
  await expect.poll(() => server.robot.status).toBe('lying_down');
  server.dark = true;
  await pass(3000);
  await expect(dialog(page)).toContainText('The connection was lost.');
  server.dark = false;
  server.staysOn = true; // an order to shut down would be seen: the page would say so
  await pass(30_000);
  await expect(page.getByRole('heading', { name: 'Shutting down' })).toHaveCount(0);
});
test('while somebody else is in control it is dimmed and says who', async ({ page, open, server }) => {
  await open('/robot', 'standing');
  const program = server.join('program', 'walk.py');
  server.robot.answer(program, { v: 1, t: 'take', seen: server.robot.round, name: 'walk.py' });
  const button = await entry(page);
  await expect(button).toHaveAttribute('aria-disabled', 'true');
  await button.click({ force: true });
  await expect(page.locator('.toast')).toHaveText('Program walk.py is in control');
});
test('a robot that stays on after the time it named is said to, and leads back', async ({ page, open, server }) => {
  server.staysOn = true;
  await open('/settings/system', 'lying');
  await page.locator('main').getByRole('button', { name: 'Shut down...' }).click(); // the same as in the menu
  await confirm(page, 'Shut down');
  await expect(page.getByRole('heading')).toHaveText('Shutting down');
  await pass(92_000);
  await expect(page.getByRole('heading')).toHaveText('The robot did not shut down');
  await page.getByRole('button', { name: 'Back to the robot' }).click();
  await expect(page.locator('.bar')).toBeVisible();
});
