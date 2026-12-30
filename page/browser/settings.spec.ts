import { PASSWORD } from '../fake/server.ts';
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, hold, test } from './setup.ts';

test('signs in, and explains Stop once', async ({ page, open, server }) => {
  await open('/', 'lying', { first: true });
  await expect(page.getByLabel('Password')).toBeFocused();
  expect(await page.evaluate(faultsOfLayout, { zoomed: false, signIn: true })).toEqual([]);
  await page.getByLabel('Password').fill('not this one at all');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('alert')).toContainText('Wrong password');
  await page.getByLabel('Password').fill(PASSWORD);
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: 'Before the first use' })).toBeVisible();
  expect(await page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
  server.robot.latch({ kind: 'button', name: 'K1' }, 'button_k1');
  await expect(page.getByRole('button', { name: 'Continue' })).toBeHidden();
  await expect(page.getByText('Press STOP now to try it.')).toBeVisible(); // nobody pressed it here
  await page.getByRole('button', { name: 'Stop', exact: true }).click();
  await expect.poll(() => server.robot.status).toBe('stopped');
  await expect(page.getByText('STOP works on this computer.')).toBeVisible();
  await page.waitForTimeout(600); // what opens under the mouse is dead for half a second
  await page.getByRole('button', { name: 'Clear stop' }).click();
  await page.getByRole('button', { name: 'Continue' }).click();
  await expect(page.getByRole('navigation', { name: 'Screens' })).toBeVisible();
  await page.reload();
  await expect(page.getByRole('navigation', { name: 'Screens' })).toBeVisible();
  await page.getByRole('navigation', { name: 'Screens' }).getByText('Settings').click();
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page.getByLabel('Password')).toBeVisible();
});
test('a robot that is slow to answer at first gets one connection from one page', async ({ page, server }) => {
  const late: (() => void)[] = [];
  let slow = true;
  await page.route('**/api/v1/session', async (route) => {
    if (slow) await new Promise<void>((done) => late.push(done));
    await route.continue().catch(() => undefined); // the page may have given up on it
  });
  await page.goto(server.url);
  await page.waitForTimeout(18_000); // the page asks again after 10 s without an answer
  expect(late.length).toBe(2);
  slow = false;
  for (const answer of late) answer();
  await expect(page.locator('#stop')).toBeVisible();
  await page.waitForTimeout(3500);
  expect(server.robot.clients.size).toBe(1);
});
test('calibrates from the first step to the restart', async ({ page, open, server }) => {
  const { robot } = server;
  await open('/calibration', 'setup');
  await page.getByRole('button', { name: 'Start' }).click();
  await expect(page.getByText('0 of 24 measured')).toBeVisible();
  expect(robot.status).toBe('stopped');
  await page.getByRole('button', { name: 'Continue' }).click({ force: true }); // dimmed, and says why
  await expect(page.getByText('Measure all joints first').first()).toBeVisible();
  for (const end of [0, 1, 2]) {
    robot.info.joints.forEach((j, i) => (robot.measured[i] = end === 2 ? 0 : (j.limits[end] ?? 0)));
    await page.waitForTimeout(400);
  }
  await expect(page.getByText('24 of 24 measured')).toBeVisible();
  await page.getByRole('button', { name: 'Continue' }).click();
  robot.measured[2] = 0.07;
  await page.waitForTimeout(300);
  await page.getByRole('button', { name: 'Set pose' }).click();
  await expect(page.getByRole('alert').filter({ hasText: 'Left front knee is 4 deg off' })).toBeVisible();
  robot.measured[2] = 0.005;
  await page.waitForTimeout(300);
  await page.getByRole('button', { name: 'Set pose' }).click();
  await page.getByRole('button', { name: 'Set level' }).click();
  await expect(page.getByText('The calibration is saved.')).toBeVisible();
  expect(server.calibrated).toHaveLength(2);
  expect(server.calibrated[1]).toMatchObject({
    tilt: { acceleration: [expect.closeTo(0.1), expect.closeTo(-0.05), expect.closeTo(9.81)] },
  });
  const anew = page.waitForEvent('load'); // the robot is another one now: calibrated
  await page.getByRole('button', { name: 'Restart programs' }).click();
  await anew;
  await expect(page.locator('.toast')).toHaveText('Reconnected');
  await expect(page.getByRole('button', { name: 'Hold to stand up' })).toBeVisible();
  await expect(page.getByText('not calibrated')).toHaveCount(0);
});
test('offers lying down when the legs are not where standing up begins', async ({ page, open, server }) => {
  await open('/', 'lying');
  server.robot.posture = 'other'; // limp, and somebody moved the legs
  await expect(page.getByText('Lie down first')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Hold to stand up' })).toHaveCount(0);
  await hold(page, 'Hold to lie down');
  await expect(page.getByRole('button', { name: 'Hold to stand up' })).toBeVisible({ timeout: 15_000 });
});
test('takes a picture and keeps it', async ({ page, open }) => {
  await open('/camera', 'lying');
  await page.getByRole('button', { name: 'Take picture' }).click();
  await page.getByRole('navigation', { name: 'Screens' }).getByText('Media').click();
  await expect(page.getByRole('heading', { name: 'Picture' })).toBeVisible();
  const picture = page.locator('.shot img');
  await expect.poll(() => picture.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(100);
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Picture' })).toBeVisible();
  await page.getByRole('button', { name: 'Delete...' }).click();
  await page.waitForTimeout(600);
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expect(page.getByText('Picture', { exact: true })).toHaveCount(0);
});
test('installs an update', async ({ page, open }) => {
  await open('/settings/update', 'lying');
  await page.getByRole('button', { name: 'Update...' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Update' }).click({ delay: 600 });
  await expect(page.getByRole('heading', { name: 'Updating to 0.4.2' })).toBeVisible();
  await expect(page.getByRole('heading', { name: /0\.4\.2/ })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole('progressbar')).toHaveCount(0, { timeout: 20_000 });
});
test('says what came of looking for an update, and not before it is known', async ({ page, open, server }) => {
  server.update = { ...server.update, newest: undefined };
  server.lookFails = { error: 'no_internet' };
  await open('/settings/update', 'lying');
  const look = page.getByRole('button', { name: 'Look for update' });
  await look.click();
  await expect(page.getByText('Looking...')).toBeVisible();
  await expect(page.getByRole('alert').filter({ hasText: 'The release page could not be reached.' })).toBeVisible();
  await expect(page.getByText('No newer version.')).toHaveCount(0);
  server.lookFails = { error: 'bad_signature', message: 'This robot has not been told yet how to know a release.' };
  await look.click();
  await expect(page.getByRole('alert').filter({ hasText: 'This robot has not been told yet' })).toBeVisible();
  server.lookFails = {};
  await look.click();
  await expect(page.getByText('No newer version.')).toBeVisible();
});
test('changes the password', async ({ page, open, server }) => {
  await open('/settings/password', 'lying');
  await page.getByLabel('Current password').fill(PASSWORD);
  await page.getByLabel('New password').fill('short');
  await page.getByRole('button', { name: 'Change password' }).click();
  expect(server.password).toBe(PASSWORD);
  await page.getByLabel('New password').fill('a much longer one 7');
  await page.getByRole('button', { name: 'Change password' }).click();
  await expect.poll(() => server.password).toBe('a much longer one 7');
});
test('the assistant asks, and is allowed for ten minutes', async ({ page, open, server }) => {
  const { robot } = server;
  await open('/', 'standing');
  const assistant = server.join('assistant', 'assistant');
  robot.answer(assistant, { v: 1, t: 'ask', reason: 'To look around the table.' });
  await expect(page.getByText('To look around the table.')).toBeVisible();
  await page.waitForTimeout(600); // what opens under the mouse is dead for half a second
  await page.getByRole('button', { name: 'Allow for 10 minutes' }).click();
  await expect.poll(() => robot.permission?.client).toBe(assistant.id);
});
