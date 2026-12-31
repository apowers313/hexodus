import { PASSWORD } from '../fake/server.ts';
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, hold, keepStanding, test } from './setup.ts';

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
  await expect(page.locator('.bar')).toContainText('Stopped');
  await expect(page.getByText('Press STOP now to try it.')).toBeVisible(); // nobody pressed it here
  await page.getByRole('button', { name: 'Stop', exact: true }).click();
  await expect.poll(() => server.robot.status).toBe('stopped');
  await expect(page.getByText('STOP works on this computer.')).toBeVisible();
  await page.getByRole('button', { name: 'Continue' }).click(); // also while it is stopped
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
  await expect.poll(() => late.length).toBe(2); // the page asks again after 10 s without an answer
  slow = false;
  for (const answer of late) answer();
  await expect(page.locator('#stop')).toBeVisible();
  await page.waitForTimeout(3500);
  expect(server.robot.clients.size).toBe(1);
});
test('measures what is level, and turns no joint', async ({ page, open, server }) => {
  await open('/settings', 'lying');
  await page.getByRole('navigation', { name: 'Settings' }).getByText('Tilt sensor').click();
  const button = page.getByRole('button', { name: 'Set level' });
  await button.click({ force: true }); // dimmed, and says why
  await expect(page.getByText('Only while it is stopped with its motors off').first()).toBeVisible();
  await page.locator('#stop').click();
  await button.click();
  await expect(page.getByText('Level is saved.')).toBeVisible();
  expect(server.calibrated).toMatchObject([
    { tilt: { acceleration: [expect.closeTo(0.1), expect.closeTo(-0.05), expect.closeTo(9.81)] } },
  ]);
  await page.getByRole('button', { name: 'Restart programs' }).click();
  await expect(page.locator('.toast')).toHaveText('Reconnected');
  await expect(page.getByRole('button', { name: 'Hold to stand up' })).toBeVisible();
});
test('sets below which charge the robot warns', async ({ page, open, server }) => {
  await open('/settings/robot', 'lying');
  const field = page.getByLabel('Warn when the battery is below (%)');
  await expect(field).toHaveValue('10');
  const save = page.getByRole('button', { name: 'Save' }).first();
  for (const wrong of ['4', '51', '10.5', '']) {
    await field.fill(wrong);
    await save.click();
    await expect(page.locator('form .err')).toHaveText('Enter a whole number from 5 to 50.');
  }
  expect(server.batteryWarning).toBe(10);
  await field.fill('25');
  await save.click();
  await expect(page.getByText('Saved: 25%. Until the programs restart, the robot warns below 10%.')).toBeVisible();
  expect(server.batteryWarning).toBe(25);
  await page.getByRole('button', { name: 'Restart programs' }).click();
  await expect(page.locator('.toast')).toHaveText('Reconnected');
  await expect(field).toHaveValue('25');
  await expect(page.getByText('Saved: 25%.')).toHaveCount(0);
});
test('sets how long the robot stands with nobody in control, and it counts at once', async ({ page, open, server }) => {
  await open('/settings/robot', 'lying');
  const field = page.getByLabel('Lie down when nobody is in control for (seconds)');
  const save = page.locator('form', { has: field }).getByRole('button', { name: 'Save' });
  await expect(field).toHaveValue('10');
  for (const wrong of ['9', '601']) {
    await field.fill(wrong);
    await save.click();
    await expect(page.locator('form .err')).toHaveText('Enter a number from 10 to 600.');
  }
  expect(server.robot.info.lie_down_after).toBe(10);
  await field.fill('300');
  await save.click();
  await expect(page.getByText('Saved. The robot now lies down after 300 s.')).toBeVisible();
  expect(server.robot.info.lie_down_after).toBe(300);
  await page.getByRole('button', { name: 'Safety rules' }).click();
  await expect(page.getByText('Nobody in control for 300 s')).toBeVisible();
});
test('chooses a chime, turns one off, and hears it here and on the robot', async ({ page, open, server }) => {
  await page.addInitScript(() => {
    const heard: string[] = [];
    Object.assign(window, { heard });
    const play = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, 'play')?.value as () => Promise<void>;
    HTMLMediaElement.prototype.play = async function (this: HTMLMediaElement) {
      await play.call(this);
      heard.push(this.duration.toFixed(2));
    };
  });
  await open('/settings/sounds', 'lying');
  const move = page.getByRole('region', { name: 'It is about to move' });
  const choice = move.getByLabel('Chime');
  await expect(choice.locator('option')).toHaveCount(3); // what is too long for the time before it moves is not offered
  await move.getByRole('button', { name: 'Hear it here' }).click();
  await expect.poll(() => page.evaluate(() => (window as unknown as { heard: string[] }).heard)).toEqual(['0.40']);
  await choice.selectOption({ label: 'It is about to move, 2' });
  await expect.poll(() => server.chimes['about_to_move']).toBe('C7:0.09 -:0.03 C7:0.09 -:0.03 E7:0.18');
  await move.getByRole('button', { name: 'Hear it on the robot' }).click();
  await expect.poll(() => server.tried).toEqual(['C7:0.09 -:0.03 C7:0.09 -:0.03 E7:0.18']);
  await expect(page.getByText('Saved. The robot plays the earlier chimes until its programs restart.')).toBeVisible();
  await move.getByRole('switch').click();
  await expect(move.getByText('it starts without a sound before it')).toBeVisible();
  expect(server.chimes['about_to_move']).toBe('off');
  const sleep = page.getByRole('region', { name: 'It lies down to sleep' });
  await sleep.getByRole('switch').click();
  await expect(sleep.getByText('the robot lies down without a sound before it')).toBeVisible();
  await sleep.getByRole('switch').click();
  await move.getByRole('switch').click();
  await expect(choice).toHaveValue('C7:0.09 -:0.03 C7:0.09 -:0.03 E7:0.18');
  await page.getByRole('button', { name: 'Restart programs' }).click();
  await expect(page.locator('.toast')).toHaveText('Reconnected');
  await expect(page.getByText('Saved. The robot plays')).toHaveCount(0);
  await move.getByRole('button', { name: 'Back to the original' }).click();
  await expect(choice).toHaveValue('G6:0.09 G6:0.09 C7:0.18');
});
test('own notes: says at once what is wrong, and stores only what can be played', async ({ page, open, server }) => {
  await open('/settings/sounds', 'lying');
  const sleep = page.getByRole('region', { name: 'It lies down to sleep' });
  await sleep.getByLabel('Chime').selectOption('Own notes');
  const notes = sleep.getByRole('textbox', { name: 'Notes' });
  await notes.fill('C6:0.2 H6:0.2');
  await expect(sleep.getByRole('alert')).toContainText('"H6:0.2"');
  await sleep.getByRole('button', { name: 'Save' }).click({ force: true }); // dimmed
  await notes.fill('C6:0.9 C6:0.9 C6:0.9');
  await expect(sleep.getByRole('alert')).toContainText('2 are the most here');
  expect(server.chimes).toEqual({});
  await notes.fill('C6:0.2 E6:0.2');
  await expect(sleep.getByRole('alert')).toHaveCount(0);
  await sleep.getByRole('button', { name: 'Hear it on the robot' }).click();
  await expect.poll(() => server.tried).toEqual(['C6:0.2 E6:0.2']); // before it is stored
  await sleep.getByRole('button', { name: 'Save' }).click();
  await expect.poll(() => server.chimes).toEqual({ sleep: 'C6:0.2 E6:0.2' });
  await page.reload();
  await expect(notes).toHaveValue('C6:0.2 E6:0.2');
});
test('stands up by itself when the legs are out of place, and says that it folds first', async ({
  page,
  open,
  server,
}) => {
  await open('/', 'lying');
  server.robot.posture = 'other'; // limp, and somebody moved the legs
  await expect(
    page.getByText('It first raises and folds its arm and draws in its legs, then it stands up'),
  ).toBeVisible();
  await hold(page, 'Hold to stand up');
  await expect(page.locator('.bar .st')).toHaveText('Folding legs...');
  await expect(page.locator('.next')).toContainText('Then it stands up.');
  await expect(page.locator('.bar .st')).toHaveText('Standing up...');
  await expect(page.locator('.bar .st')).toHaveText('Standing', { timeout: 20_000 });
});
test('a standing robot whose arm was pushed beyond its range folds it after one press', async ({
  page,
  open,
  server,
}) => {
  await open('/', 'standing');
  await keepStanding(page);
  server.robot.bumped = true;
  await expect(page.locator('.next')).toContainText('A joint is beyond its range');
  await hold(page, 'Hold to fold the arm');
  await expect(page.locator('.next').getByRole('button', { name: 'Drive' })).toBeVisible();
});
test('installs an update', async ({ page, open }) => {
  await open('/settings/update', 'lying');
  await page.getByRole('button', { name: 'Update...' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Update' }).click({ delay: 600 });
  await expect(page.getByRole('heading', { name: 'Updating to 0.4.2' })).toBeVisible();
  await expect(page.getByRole('heading', { name: /0\.4\.2/ })).toBeVisible();
  await expect(page.getByRole('progressbar')).toHaveCount(0);
});
test('says where the software is from', async ({ page, open, server }) => {
  const signed = {
    signed: true,
    repository: 'apowers313/hexodus',
    commit: '5f7a98c05f7a98c05f7a98c05f7a98c05f7a98c0',
    time: '2027-01-14T09:12:00Z',
  };
  const own = '0.4.1-own.3f2a91c0';
  server.update = {
    ...server.update,
    running: own,
    origin: { signed: false, by: 'owner@laptop, over SSH', time: '2027-01-15T20:40:00Z' },
    newest: { version: '0.4.2', host: 1, origin: signed },
  };
  await open('/settings/update', 'lying');
  const built = page.getByText('Signed. Built by GitHub from apowers313/hexodus, commit 5f7a98c, 2027-01-14');
  await expect(built).toBeVisible();
  await expect(page.getByText('Not signed. Put on by owner@laptop, over SSH, 2027-01-15')).toBeVisible();
  server.update = { ...server.update, running: '0.4.2', newest: undefined, origin: signed };
  await expect(page.getByRole('heading', { name: 'Version 0.4.2' })).toBeVisible();
  await expect(built).toBeVisible();
  server.update = { ...server.update, origin: undefined };
  await expect(page.getByText('Not recorded')).toBeVisible();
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
  server.lookFails = { error: 'bad_signature', message: 'Signed by GitHub, but built from somebody/hexodus.' };
  await look.click();
  await expect(page.getByRole('alert').filter({ hasText: 'built from somebody/hexodus' })).toBeVisible();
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
  await expect(page.locator('.msg')).toContainText('Lying down in'); // nobody is in control, as most often when it asks
  const assistant = server.join('assistant', 'assistant');
  robot.answer(assistant, { v: 1, t: 'ask', reason: 'To look around the table.' });
  await expect(page.getByText('To look around the table.')).toBeVisible();
  await expect(page.locator('#panel')).toContainText('With nobody in control, the robot lies down in');
  await page.waitForTimeout(600); // what opens under the mouse is dead for half a second
  await page.getByRole('button', { name: 'Allow for 10 minutes' }).click();
  await expect.poll(() => robot.permission?.client).toBe(assistant.id);
});
test('what is used comes first: buttons over the check, the settings file closed under the one setting', async ({
  page,
  open,
}) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await open('/settings', 'lying');
  for (const name of ['Check system', 'Restart programs', 'Shut down...'])
    await expect(page.getByRole('button', { name })).toBeInViewport({ ratio: 1 });
  await page.getByRole('button', { name: 'Safety rules' }).click();
  await expect(page.getByText('The time before it lies down is set on the page Robot settings.')).toBeVisible();
  const joint = page.getByText('Left front hip (servo 5)');
  await expect(joint).toBeHidden();
  await page.getByText('How far each joint moves').click();
  await expect(joint).toBeVisible();
  await page.getByRole('button', { name: 'Robot settings' }).click();
  await expect(page.getByRole('button', { name: 'Save' })).toHaveCount(2);
  await expect(page.getByText('speed.x')).toBeHidden();
  await page.getByText("All settings in the robot's settings file").click();
  await expect(page.getByText('They are changed in the file /etc/rospider/robot.toml')).toBeVisible();
  await expect(page.getByText('speed.x')).toBeVisible();
});
