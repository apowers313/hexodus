import type { Page } from '@playwright/test';
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, glass, hide, hold, holdMouse, middle, tap, test } from './setup.ts';

const rows = (page: Page) => page.locator('.two24 tbody tr');
const names = (page: Page) => page.locator('.two24 tbody th').allTextContents();
test('checks the servos: every one stands there from the start, with one of four words that changes live', async ({
  page,
  open,
  server,
}) => {
  const noFaults = async () =>
    expect(await page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
  const box = page.getByRole('region', { name: 'Check servos' });
  await open('/settings/maintenance', 'lying');
  await expect(box).toContainText('40 cm free around and above it');
  await expect(box).toContainText('About 3.5 min.');
  await expect(box).toContainText('Keep this tab in front and watch the robot');
  await expect(rows(page)).toHaveCount(24);
  await expect(rows(page).filter({ hasText: 'Not checked' })).toHaveCount(24);
  await expect(box).toContainText('Last check-');
  await noFaults();
  const before = await names(page);

  await hold(page, 'Hold to start');
  await expect(box).toContainText('Last checkRunning');
  await expect(page.getByText('Now: Base turn. About 3 min left.')).toBeVisible();
  await expect(page.locator('#stop')).toBeVisible();
  await expect(rows(page).filter({ hasText: 'In progress' })).toHaveText(/Base turn\s*In progress/);
  await expect(rows(page).filter({ hasText: 'Not checked' })).toHaveCount(23);
  await expect(page.locator('progress')).toHaveCount(0);
  const text = 'It does not answer. Check the plugs of its cable and of the servo before it.';
  const servos = server.servos({ limb_yaw: 'good', limb_shoulder: 'attention', limb_elbow: 'in_progress' }, text);
  server.selfCheck = { ...server.selfCheck, doing: 'Elbow', left: 160, servos };
  await expect(rows(page).filter({ hasText: 'Passed' })).toHaveText(/Base turn\s*Passed/);
  await expect(rows(page).filter({ hasText: 'Failed' })).toHaveText(/Shoulder\s*Failed\s*It does not answer/);
  await expect(rows(page).filter({ hasText: 'In progress' })).toHaveText(/Elbow\s*In progress/);
  await noFaults();

  const all = Object.fromEntries(server.robot.info.joints.map((j) => [j.name, 'good' as const]));
  server.selfCheck = {
    ...server.selfCheck, running: false, doing: '', left: 0, time: '2026-12-31T10:00:00Z',
    servos: server.servos({ ...all, limb_shoulder: 'attention' }, text),
  }; // prettier-ignore
  await expect(box).toContainText('Passed23Failed1Not checked0');
  await expect(rows(page).filter({ hasText: 'Failed' })).toContainText('It does not answer');
  await expect(page.getByText("The robot can't tell if a hip")).toBeVisible();
  expect(await names(page)).toEqual(before); // each at its place
  await noFaults();
});
test('ends the check, and offers one while the robot stands', async ({ page, open, server }) => {
  await open('/settings/maintenance', 'lying');
  await hold(page, 'Hold to start');
  await page.getByRole('button', { name: 'Cancel' }).click();
  await expect(page.getByText('You ended the check.')).toBeVisible();
  expect(server.selfCheck.running).toBe(false);
  await open('/settings/maintenance', 'standing');
  await expect(page.getByText('If it stands, it lies down first.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Hold to start' })).toBeVisible();
});
test('a hold acts after a second, not before; it goes on when the button moves away under a still hand, and ends when the hand slides off', async ({
  page,
  open,
  server,
}) => {
  await open('/settings/maintenance', 'lying');
  await tap(page.getByRole('button', { name: 'Hold to start' }), 100);
  await page.waitForTimeout(1200);
  await holdMouse(page, 'Hold to start');
  await page.mouse.move(5, 300);
  await page.waitForTimeout(1300);
  await page.mouse.up();
  expect(server.selfCheck.running).toBe(false);
  await holdMouse(page, 'Hold to start');
  await page.waitForTimeout(200);
  await page.locator('.hold').evaluate((el) => (el.style.marginTop = '90px'));
  await expect.poll(() => server.selfCheck.running).toBe(true);
  await page.mouse.up();
});
test.describe('with a finger', () => {
  test.skip(({ browserName }) => browserName !== 'chromium', 'the test tool puts no finger on the other browsers');
  test.use({ hasTouch: true });
  test('a hold ends when the finger slides off, and acts when it stays', async ({ page, open, server }) => {
    await open('/settings/maintenance', 'lying');
    const finger = await glass(page);
    const [x, y] = await middle(page, 'Hold to start');
    await finger.down(1, [x, y]);
    await expect(page.locator('.hold')).toHaveClass(/holding/);
    await finger.move(1, [x, y - 60]);
    await expect(page.locator('.hold')).not.toHaveClass(/holding/);
    await page.waitForTimeout(1300);
    expect(server.selfCheck.running).toBe(false);
    await finger.lift(1);
    await finger.down(1, [x, y]);
    await finger.move(1, [x + 6, y + 2]);
    await expect.poll(() => server.selfCheck.running).toBe(true);
    await finger.lift(1);
  });
});
test('while the robot is stopped the button stays, dimmed, and says why', async ({ page, open, server }) => {
  await open('/settings/maintenance', 'stopped');
  await expect(page.getByRole('button', { name: 'Hold to start' })).toHaveAttribute('aria-disabled', 'true');
  await hold(page, 'Hold to start');
  await expect(page.locator('.toast')).toHaveText('Clear the stop first');
  expect(server.selfCheck.running).toBe(false);
});
test('a hidden page does not count as somebody who watches the check', async ({ page, open, server }) => {
  await open('/settings/maintenance', 'lying');
  let asked = 0;
  page.on('request', (r) => {
    if (r.method() === 'GET' && r.url().endsWith('/self-check')) asked++;
  });
  await hold(page, 'Hold to start');
  await expect(page.getByText('Keep hands away and keep this tab in front.')).toBeVisible();
  await expect.poll(() => asked).toBeGreaterThan(2);
  await hide(page);
  const before = asked;
  await page.waitForTimeout(3000);
  expect(asked).toBe(before);
  server.selfCheck = { ...server.selfCheck, doing: '', left: 0 };
  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { value: false, configurable: true });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await expect(page.getByText('Now: Finishing.')).toBeVisible();
});
