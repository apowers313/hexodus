import type { Page } from '@playwright/test';
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, hide, hold, test } from './setup.ts';

/** What stands beside each servo, by its number and short name, in the order of the page. */
const words = (page: Page) =>
  page
    .locator('.servos li')
    .evaluateAll((all) => all.map((li) => [...li.querySelectorAll('span')].map((s) => s.textContent.trim())));
test('checks the servos: every one stands there from the start, with one of four words that changes live', async ({
  page,
  open,
  server,
}) => {
  const noFaults = async () =>
    expect(await page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
  await open('/settings/servos', 'lying');
  await expect(page.getByRole('heading', { name: 'Check servos' })).toBeVisible();
  await expect(page.getByText('40 cm free around and above it')).toBeVisible();
  await expect(page.getByText('It takes about 3.5 minutes.')).toBeVisible();
  await expect(page.getByText('Keep this page in front and watch the robot')).toBeVisible();
  await expect(page.locator('.servos li')).toHaveCount(24);
  expect(new Set((await words(page)).map(([, word]) => word))).toEqual(new Set(['Not checked']));
  await expect(page.locator('.servos h2')).toHaveText([
    'Left front leg', 'Left middle leg', 'Left rear leg', 'Right front leg', 'Right middle leg', 'Right rear leg', 'Arm',
  ]); // prettier-ignore
  await expect(page.getByText('Last check')).toHaveCount(0);
  await noFaults();
  const before = (await words(page)).map(([name]) => name);

  await hold(page, 'Hold to start');
  await expect(page.getByRole('heading', { name: 'Checking servos' })).toBeVisible();
  await expect(page.getByText('Now: Base turn. About 3 minutes left.')).toBeVisible();
  await expect(page.locator('#stop')).toBeVisible();
  await expect(page.locator('.servos .in_progress')).toHaveText(/Base turn\s*In progress/);
  await expect(page.locator('.servos .not_checked')).toHaveCount(23);
  await expect(page.locator('progress')).toHaveCount(0);
  const text = 'It does not answer. Check the plugs of its cable and of the servo before it.';
  const servos = server.servos({ limb_yaw: 'good', limb_shoulder: 'attention', limb_elbow: 'in_progress' }, text);
  server.selfCheck = { ...server.selfCheck, doing: 'Elbow', left: 160, servos };
  await expect(page.locator('.servos .good')).toHaveText(/Base turn\s*Passed/);
  await expect(page.locator('.servos .attention')).toHaveText(/Shoulder\s*Failed\s*It does not answer/);
  await expect(page.locator('.servos .in_progress')).toHaveText(/Elbow\s*In progress/);
  await noFaults();

  const all = Object.fromEntries(server.robot.info.joints.map((j) => [j.name, 'good' as const]));
  server.selfCheck = {
    ...server.selfCheck, running: false, doing: '', left: 0, time: '2026-12-31T10:00:00Z',
    servos: server.servos({ ...all, limb_shoulder: 'attention' }, text),
  }; // prettier-ignore
  await expect(page.getByText('1 failed, 23 passed')).toBeVisible();
  await expect(page.locator('.servos .attention')).toContainText('It does not answer');
  await expect(page.getByText('The robot cannot feel whether a hip')).toBeVisible();
  expect((await words(page)).map(([name]) => name)).toEqual(before); // each at its place
  await noFaults();
});
test('says what the robot set by itself, and takes it back', async ({ page, open, server }) => {
  const servos = server.servos({ lm_lower: 'good' }, 'Turns from -85 to 116 degrees. Set by itself: 7 degrees.');
  const note = 'Set by itself: Left middle knee, 7 degrees.';
  server.selfCheck = { ...server.selfCheck, servos, notes: [note], can_undo: true };
  await open('/settings/servos', 'lying');
  await expect(page.getByText(note)).toBeVisible();
  await expect(page.locator('.servos .good')).toContainText('Turns from -85 to 116 degrees.');
  expect(await page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
  await hold(page, 'Hold to undo');
  await expect(page.getByText('What the robot had set by itself is undone.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Hold to undo' })).toHaveCount(0);
});
test('says at a servo that was exchanged why it is not checked', async ({ page, open, server }) => {
  const text = 'It was exchanged since then. Check the servos again.';
  server.selfCheck = { ...server.selfCheck, servos: server.servos({ lm_lower: 'not_checked' }, text) };
  await open('/settings/servos', 'lying');
  await expect(page.locator('.servos .not_checked')).toHaveCount(24);
  await expect(page.locator('.servos .not_checked p')).toHaveText([text]); // the others have nothing more to say
  expect(await page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
});
test('ends the check, and offers one while the robot stands', async ({ page, open, server }) => {
  await open('/settings/servos', 'lying');
  await hold(page, 'Hold to start');
  await page.getByRole('button', { name: 'End check and lie down' }).click();
  await expect(page.getByText('You ended the check.')).toBeVisible();
  expect(server.selfCheck.running).toBe(false);
  await open('/settings/servos', 'standing');
  await expect(page.getByText('If the robot stands, it lies down first.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Hold to start' })).toBeVisible();
});
test('a hidden page does not count as somebody who watches the check', async ({ page, open, server }) => {
  await open('/settings/servos', 'lying');
  let asked = 0;
  page.on('request', (r) => {
    if (r.method() === 'GET' && r.url().endsWith('/self-check')) asked++;
  });
  await hold(page, 'Hold to start');
  await expect(page.getByText('keep this page in front')).toBeVisible();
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
