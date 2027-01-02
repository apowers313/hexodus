import type { Page } from '@playwright/test';
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, glass, hide, hold, holdMouse, middle, pass, test } from './setup.ts';

const rows = (page: Page) => page.locator('.two24 tbody tr');
const names = (page: Page) => page.locator('.two24 tbody th').allTextContents();
test('checks the servos: every one stands there from the start, with one of four words that changes live', async ({
  page,
  open,
  server,
}) => {
  const noFaults = () => expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
  const box = page.getByRole('region', { name: 'Check servos' });
  await open('/settings/maintenance', 'lying');
  await expect(box).toContainText('40 cm free around and above it');
  await expect(box).toContainText('About 14 min.');
  await expect(box).toContainText('Keep this tab in front and watch the robot');
  await expect(rows(page)).toHaveCount(24);
  await expect(rows(page).filter({ hasText: 'Not checked' })).toHaveCount(24);
  await expect(box).toContainText('Last check-');
  await noFaults();
  const before = await names(page);

  await hold(page, 'Hold to start');
  await expect(box).toContainText('Last checkRunning');
  await expect(page.getByText('Now: Base turn. About 13.5 min left.')).toBeVisible();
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
test('says what the robot set by itself, and takes it back', async ({ page, open, server }) => {
  const servos = server.servos(
    { lm_lower: 'good', lf_lower: 'good' },
    'Turns from -85 to 116 degrees; the drawing ends it at -87 and 118. Set by itself: 7 degrees.',
  );
  const note = 'Set by itself: Left middle knee, 7 degrees.';
  servos.forEach((s) => s.reached && (s.reached = { low: -1.484, high: 2.025 }));
  server.selfCheck = { ...server.selfCheck, servos, notes: [note], can_undo: true };
  await open('/settings/maintenance', 'lying');
  await expect(page.getByText(note)).toBeVisible();
  const row = rows(page).filter({ hasText: 'Left middle knee' });
  await expect(row.getByRole('cell')).toHaveText(['PassedSet by itself: 7 degrees.', '-85 to 116']); // each fact once
  await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
  await page.getByRole('button', { name: 'Undo...' }).click();
  await expect(page.getByRole('dialog')).toContainText('The programs restart.');
  await pass(600); // what opens under the mouse is dead for half a second
  await page.getByRole('dialog').getByRole('button', { name: 'Undo' }).click();
  await expect(page.getByText('What the robot had set by itself is undone.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Undo...' })).toHaveCount(0);
});
test('undoes nothing while the motors are on, and says why', async ({ page, open, server }) => {
  server.selfCheck = { ...server.selfCheck, servos: server.servos(), can_undo: true };
  await open('/settings/maintenance', 'standing');
  const undo = page.getByRole('button', { name: 'Undo...' });
  await expect(undo).toHaveAttribute('aria-disabled', 'true');
  await undo.click({ force: true });
  await expect(page.locator('.toast')).toHaveText('Lie down and turn off the motors first');
  expect(server.selfCheck.can_undo).toBe(true);
});
test('says at a servo that was exchanged why it is not checked', async ({ page, open, server }) => {
  const text = 'It was exchanged since then. Check the servos again.';
  const servos = server.servos({ lm_lower: 'not_checked' }, text);
  server.selfCheck = { ...server.selfCheck, servos };
  await open('/settings/maintenance', 'lying');
  await expect(rows(page).filter({ hasText: 'Not checked' })).toHaveCount(24);
  // the others have nothing more to say
  await expect(rows(page).filter({ hasText: text })).toHaveText(/^Left middle kneeNot checked\s*It was exchanged/);
  await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
});
test('says that it rests, and that it waits for this tab', async ({ page, open, server }) => {
  const running = { ...server.selfCheck, servos: server.servos(), running: true };
  server.selfCheck = { ...running, doing: 'Letting the servos cool down', left: 400 };
  await open('/settings/maintenance', 'lying');
  await expect(page.getByText('Now: Letting the servos cool down. About 6.5 min left.')).toBeVisible();
  server.selfCheck = { ...running, doing: 'Paused until this tab is in front again', left: 400 };
  await expect(page.getByText('Now: Paused until this tab is in front again. About 6.5 min left.')).toBeVisible();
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
  await holdMouse(page, 'Hold to start');
  await pass(900);
  await page.mouse.up();
  await pass(1200);
  await holdMouse(page, 'Hold to start');
  await page.mouse.move(5, 300);
  await pass(1300);
  await page.mouse.up();
  expect(server.selfCheck.running).toBe(false);
  await holdMouse(page, 'Hold to start');
  await pass(200);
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
    await pass(1300);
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
  await pass(3000);
  expect(asked).toBe(before);
  server.selfCheck = { ...server.selfCheck, doing: '', left: 0 };
  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { value: false, configurable: true });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await expect(page.getByText('Now: Finishing.')).toBeVisible();
});
