import type { SelfCheck } from '../src/contract/http.ts';
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, hide, hold, test } from './setup.ts';

test('checks the servos: says before what will move, shows how it goes on, and what was found', async ({
  page,
  open,
  server,
}) => {
  await open('/settings/servos', 'lying');
  await expect(page.getByRole('heading', { name: 'Check servos' })).toBeVisible();
  await expect(page.getByText('40 cm free around and above it')).toBeVisible();
  await expect(page.getByText('It takes about 3.5 minutes.')).toBeVisible();
  expect(await page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
  await hold(page, 'Hold to start');
  await expect(page.getByRole('heading', { name: 'Checking servos' })).toBeVisible();
  await expect(page.getByText('Now: Base turn. Takes about 3 minutes more.')).toBeVisible();
  await expect(page.locator('#stop')).toBeVisible();
  const servos: SelfCheck['servos'] = server.robot.info.joints.map((j) => ({
    joint: j.name, title: j.title, ...(j.servo !== undefined && { servo: j.servo }), result: 'good', text: 'Answers, follows and stays cool.',
  })); // prettier-ignore
  const knee = servos[5];
  if (!knee) throw new Error('no such servo');
  Object.assign(knee, { result: 'attention', text: 'Its horn seems to be mounted one tooth off.' });
  server.selfCheck = { ...server.selfCheck, running: false, doing: '', left: 0, time: '2026-12-31T10:00:00Z', servos };
  await expect(page.getByText('1 needs attention, 23 good')).toBeVisible();
  const first = page.locator('.job .line').first();
  await expect(first).toContainText(`${knee.servo ?? ''} ${knee.title}`.trim());
  await expect(first).toContainText('one tooth off');
  await expect(page.getByText('The robot cannot feel whether a hip')).toBeVisible();
  expect(await page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
});
test('ends the check, and offers none while the robot stands', async ({ page, open, server }) => {
  await open('/settings/servos', 'lying');
  await hold(page, 'Hold to start');
  await page.getByRole('button', { name: 'End check and lie down' }).click();
  await expect(page.getByText('You ended the check.')).toBeVisible();
  expect(server.selfCheck.running).toBe(false);
  await open('/settings/servos', 'standing');
  await expect(page.getByText('The robot must lie with its motors off.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Hold to start' })).toHaveCount(0);
  await hold(page, 'Hold to lie down');
  await expect(page.getByRole('button', { name: 'Hold to start' })).toBeVisible();
});
test('a hidden page does not count as somebody who watches the check', async ({ page, open, server }) => {
  await open('/settings/servos', 'lying');
  let asked = 0;
  page.on('request', (r) => {
    if (r.method() === 'GET' && r.url().endsWith('/self-check')) asked++;
  });
  await hold(page, 'Hold to start');
  await expect(page.getByText('keep this screen open')).toBeVisible();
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
