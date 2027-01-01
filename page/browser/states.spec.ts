// What Home keeps in every state of the robot: its rows, both STOP buttons, and whatever still works.
import type { Locator, Page } from '@playwright/test';
import type { FakeServer } from '../fake/server.ts';
import { expect, keepStanding, test } from './setup.ts';

/** Five points of it, none of them under something else. */
const free = (of: Locator) =>
  of.evaluate((el) => {
    const r = el.getBoundingClientRect();
    return [[0.5, 0.5], [0.1, 0.1], [0.9, 0.1], [0.1, 0.9], [0.9, 0.9]].every(([x = 0, y = 0]) =>
      el.contains(document.elementFromPoint(r.left + r.width * x, r.top + r.height * y)),
    );
  }); // prettier-ignore
/** How much of itself is seen, with all that it stands in. */
const seen = (of: Locator) =>
  of.evaluate((el) => {
    let all = 1;
    for (let e: Element | null = el; e; e = e.parentElement) all *= Number(getComputedStyle(e).opacity);
    return all;
  });
const more = (page: Page) => page.locator('.rows').getByRole('button', { name: 'More' });
const away = async (page: Page, server: FakeServer) => {
  await keepStanding(page);
  await expect(page.locator('.cam img')).toBeVisible();
  server.dark = true;
  server.cut();
};

test.describe('on a phone held sideways', () => {
  test.use({ hasTouch: true, viewport: { width: 844, height: 390 } });
  for (const [name, state, begin] of [
    ['Details of a stop', 'tilted', () => undefined], // it opens by itself
    ['a question of the assistant', 'standing', (_, server) => server.robot.answer(server.join('assistant', 'assistant'), { v: 1, t: 'ask', reason: 'to look under the table' })],
    ['a lost connection', 'standing', away],
    ['a stop that nobody confirms', 'standing', async (page, server) => {
      await away(page, server);
      await page.locator('#stop').click();
    }],
  ] as [string, string, (page: Page, server: FakeServer) => unknown][])
    test(`${name} leaves the rows of Home in sight`, async ({ page, open, server }) => {
      await open('/', state, { controls: 'joysticks' });
      await begin(page, server);
      await expect(page.locator('.p-text, .must')).toBeVisible();
      for (const row of [page.locator('.psw'), page.locator('.opener').first(), more(page)])
        await expect.poll(() => free(row)).toBe(true);
    });
}); // prettier-ignore

test('without a connection the last picture stays, and the card says what the robot does and how to stop it', async ({
  page,
  open,
  server,
}) => {
  await open('/', 'standing', { controls: 'joysticks' });
  await away(page, server);
  const card = page.locator('.next');
  await expect(card).toContainText('lies down after 10 s');
  await expect(card).toContainText('turn off power switch S1, on the right side of the robot');
  await expect(page.locator('.panel')).toHaveCount(0);
  await expect(page.locator('.cam img')).toBeVisible();
  await expect(page.locator('.cam')).toContainText(/Video paused\. Last frame \d+ s ago\./);
  for (const name of ['Take photo', 'Body', 'Arm'])
    // on a wide window the groups are open
    for (const b of await page.locator('.rows').getByRole('button', { name, exact: true }).all())
      await expect(b).toHaveAttribute('aria-disabled', 'true');
  expect(await seen(more(page))).toBe(1);
  await page.locator('#stop').click();
  await expect(page.locator('.msg')).toContainText('Robot may still be moving');
  const sent = server.stopsReceived;
  server.dark = false;
  await page.locator('.msg').getByRole('button', { name: 'Retry' }).click();
  await expect.poll(() => server.stopsReceived).toBeGreaterThan(sent);
  await expect.poll(() => server.robot.status).toBe('stopped');
});

for (const [width, height] of [
  [390, 844],
  [360, 640],
] as const)
  test(`at ${width} x ${height} nothing covers or dims the second STOP`, async ({ page, open, server }) => {
    await page.setViewportSize({ width, height });
    await open('/', 'standing', { controls: 'joysticks' });
    await keepStanding(page);
    const stop = page.locator('.stop2');
    await page.getByRole('button', { name: 'Menu' }).click();
    await expect(page.getByRole('navigation', { name: 'Screens' })).toBeVisible();
    expect(await free(stop)).toBe(true);
    await page.getByRole('button', { name: 'Menu' }).click();
    await more(page).click();
    expect(await free(stop)).toBe(true);
    await page.getByRole('dialog').getByRole('button', { name: 'Keyboard shortcuts' }).click();
    await expect(page.locator('.shortcuts')).toBeVisible();
    expect(await free(stop)).toBe(true);
    await page.getByRole('dialog').getByRole('button', { name: 'Close' }).click();
    server.dark = true;
    server.cut();
    await expect(page.locator('.msg')).toContainText('Connection lost');
    expect(await seen(stop)).toBe(1);
    expect(await free(stop)).toBe(true);
  });

for (const [state, says] of [
  ['warm', 'Left front knee is warm. Walking resumes below 68 C.'],
  ['batteryTooLow', 'The battery is too low to walk. Charge it.'],
] as const)
  test(`${state}: only walking waits, and the card says for what`, async ({ page, open, server }) => {
    await page.setViewportSize({ width: 1024, height: 768 });
    await open('/', state, { controls: 'joysticks' });
    await keepStanding(page);
    await expect(page.locator('.next')).toContainText(says);
    await expect(page.locator('[data-stick=walk]')).toHaveClass(/off/);
    for (const stick of ['turn', 'reach', 'lift']) {
      await expect(page.locator(`[data-stick=${stick}]`)).toBeVisible();
      await expect(page.locator(`[data-stick=${stick}]`)).not.toHaveClass(/off/);
    }
    await page.locator('.opener', { hasText: 'Body' }).click();
    const height = page.getByRole('region', { name: 'Body' }).locator('header');
    const before = await height.textContent();
    await page.getByRole('button', { name: 'Lower the body' }).click();
    await expect(height).not.toHaveText(before ?? '');
    await page.keyboard.press('w');
    await expect(page.locator('.toast')).toHaveCount(1);
    expect(server.robot.stand.y).toBe(0);
  });

test('a window for which the robot has no room says so, and not that the connection is lost', async ({
  page,
  open,
  server,
}) => {
  await open('/', 'lying');
  server.full = "The robot's website is already open 9 times. Close one of them first.";
  server.cut();
  await expect(page.locator('.msg')).toContainText(server.full);
  server.full = '';
  await expect(page.locator('.msg')).toHaveCount(0);
});
