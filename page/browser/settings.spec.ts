import { PASSWORD } from '../fake/server.ts';
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, goTo, keepStanding, slide, test } from './setup.ts';

test('signs in, and explains Stop once', async ({ page, open, server }) => {
  await open('/', 'lying', { first: true });
  await expect(page.getByLabel('Password')).toBeFocused();
  await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: false, signIn: true })).toEqual([]);
  await page.getByLabel('Password').fill('not this one at all');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('alert')).toContainText('Wrong password');
  await page.getByLabel('Password').fill(PASSWORD);
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: 'Before first use' })).toBeVisible();
  await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
  server.robot.latch({ kind: 'button', name: 'K1' }, 'robot_button');
  await expect(page.locator('.bar')).toContainText('Stopped');
  await expect(page.getByText('Press STOP now to try it.')).toBeVisible(); // nobody pressed it here
  await page.locator('#stop').click();
  await expect.poll(() => server.robot.status).toBe('stopped');
  await expect(page.getByText('STOP works on this device.')).toBeVisible();
  await page.getByRole('button', { name: 'Continue' }).click(); // also while it is stopped
  await expect(page.getByRole('button', { name: 'Menu' })).toBeVisible();
  await page.reload();
  await expect(page.getByRole('button', { name: 'Menu' })).toBeVisible();
  await goTo(page, 'Settings');
  await page.getByRole('tab', { name: 'Security' }).click();
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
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
  await open('/settings/maintenance', 'lying');
  await expect(page.getByText('No problems found')).toBeVisible(); // above it: what comes later moves the button
  const button = page.getByRole('button', { name: 'Calibrate' });
  await button.click({ force: true }); // dimmed, and says why
  await expect(page.locator('.toast')).toHaveText('Stop the robot and turn off its motors first');
  await page.locator('#stop').click();
  await button.click();
  await expect(page.getByText('Saved. Takes effect after the programs restart')).toBeVisible();
  expect(server.calibrated).toMatchObject([
    { tilt: { acceleration: [expect.closeTo(0.1), expect.closeTo(-0.05), expect.closeTo(9.81)] } },
  ]);
  await page.getByRole('button', { name: 'Open System' }).click();
  await page.getByRole('button', { name: 'Restart programs' }).click();
  await expect(page.locator('.toast')).toHaveText('Reconnected');
  await expect(page.locator('.bar')).toContainText('Motors off');
});
test('sets below which charge the robot warns', async ({ page, open, server }) => {
  await open('/settings/robot', 'lying');
  const field = page.getByLabel('Battery warning');
  const row = page.locator('form', { has: field });
  await expect(field).toHaveValue('10');
  for (const wrong of ['4', '51', '10.5', '']) {
    await field.fill(wrong);
    await row.getByRole('button', { name: 'Save' }).click();
    await expect(row.getByRole('alert')).toHaveText('Enter a whole number from 5 to 50');
  }
  expect(server.batteryWarning).toBe(10);
  await field.fill('25');
  await row.getByRole('button', { name: 'Save' }).click();
  const later = page.getByText('Takes effect after the programs restart. Until then, the robot warns at 10%.');
  await expect(later).toBeVisible();
  expect(server.batteryWarning).toBe(25);
  await page.getByRole('tab', { name: 'System' }).click();
  await page.getByRole('button', { name: 'Restart programs' }).click();
  await expect(page.locator('.toast')).toHaveText('Reconnected');
  await page.getByRole('tab', { name: 'Robot' }).click();
  await expect(field).toHaveValue('25');
  await expect(later).toHaveCount(0);
});
test('sets how long the robot stands with no one in control, and it counts at once', async ({ page, open, server }) => {
  await open('/settings/robot', 'lying');
  const field = page.getByLabel('Lie down after');
  const row = page.locator('form', { has: field });
  await expect(field).toHaveValue('10');
  for (const wrong of ['9', '601']) {
    await field.fill(wrong);
    await row.getByRole('button', { name: 'Save' }).click();
    await expect(row.getByRole('alert')).toHaveText('Enter a number from 10 to 600');
  }
  expect(server.robot.info.lie_down_after).toBe(10);
  await field.fill('300');
  await row.getByRole('button', { name: 'Save' }).click();
  await expect(page.locator('.toast')).toHaveText('Saved');
  expect(server.robot.info.lie_down_after).toBe(300);
  await page.getByRole('tab', { name: 'Safety' }).click();
  await expect(page.getByRole('row', { name: 'No one in control' })).toContainText('300 s');
});
test('shows a text on the display of the robot', async ({ page, open, server }) => {
  await open('/settings/robot', 'lying');
  await page.getByLabel('Display text').fill('Hello');
  await page.getByRole('button', { name: 'Send' }).click();
  await expect(page.locator('.toast')).toHaveText('Sent to the display');
  expect(server.displayed).toEqual(['Hello']);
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
  await open('/settings/robot', 'lying');
  const move = page.getByRole('region', { name: 'A program is about to move the robot' });
  const choice = move.getByLabel('Chime');
  await expect(choice.locator('option')).toHaveCount(3); // what is too long for the time before it moves is not offered
  await move.getByRole('button', { name: 'Play here' }).click();
  await expect.poll(() => page.evaluate(() => (window as unknown as { heard: string[] }).heard)).toEqual(['0.40']);
  await choice.selectOption({ label: 'Rising, 3 notes (2)' });
  await expect.poll(() => server.chimes['about_to_move']).toBe('C7:0.09 -:0.03 C7:0.09 -:0.03 E7:0.18');
  await move.getByRole('button', { name: 'Play on robot' }).click();
  await expect.poll(() => server.tried).toEqual(['C7:0.09 -:0.03 C7:0.09 -:0.03 E7:0.18']);
  await move.getByRole('switch').click();
  await expect(move.getByText('the robot starts moving without warning')).toBeVisible();
  expect(server.chimes['about_to_move']).toBe('off');
  const sleep = page.getByRole('region', { name: 'Lying down: no one in control' });
  await sleep.getByRole('switch').click();
  await expect(sleep.getByText('the robot lies down without warning')).toBeVisible();
  await sleep.getByRole('switch').click();
  await move.getByRole('switch').click();
  await expect(choice).toHaveValue('C7:0.09 -:0.03 C7:0.09 -:0.03 E7:0.18');
  await move.getByRole('button', { name: 'Reset' }).click();
  await expect(choice).toHaveValue('G6:0.09 G6:0.09 C7:0.18');
});
test('own notes: says at once what is wrong, and stores only what can be played', async ({ page, open, server }) => {
  await open('/settings/robot', 'lying');
  const sleep = page.getByRole('region', { name: 'Lying down: no one in control' });
  await sleep.getByLabel('Chime').selectOption('Custom...');
  const notes = sleep.getByRole('textbox', { name: 'Notes' });
  await notes.fill('C6:0.2 H6:0.2');
  await expect(sleep.getByRole('alert')).toContainText('"H6:0.2"');
  await sleep.getByRole('button', { name: 'Save' }).click({ force: true }); // dimmed
  await notes.fill('C6:0.9 C6:0.9 C6:0.9');
  await expect(sleep.getByRole('alert')).toContainText('2 are the most here');
  expect(server.chimes).toEqual({});
  await notes.fill('C6:0.2 E6:0.2');
  await expect(sleep.getByRole('alert')).toHaveCount(0);
  await sleep.getByRole('button', { name: 'Play on robot' }).click();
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
  server.robot.limp_at = 2; // a busy computer, whose browser pauses for a moment, does not end the motion
  await expect(page.getByText('The robot will fold its arm and draw in its legs, then stand up.')).toBeVisible();
  await slide(page, 'stand up');
  await expect(page.locator('.bar .st strong')).toHaveText('Folding legs...');
  await expect(page.locator('.next')).toContainText('Then it stands up.');
  await expect(page.locator('.bar .st strong')).toHaveText('Standing up...');
  await expect(page.locator('.bar .st strong')).toHaveText('Standing', { timeout: 20_000 });
});
test('installs an update', async ({ page, open }) => {
  await open('/settings/system', 'lying');
  await page.getByRole('button', { name: 'Update...' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Update' }).click({ delay: 600 });
  await expect(page.getByText("Don't turn off the robot.")).toBeVisible();
  await expect(page.getByRole('progressbar', { name: 'Installing 0.4.2' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Software' })).toContainText('Installed0.4.2');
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
  await open('/settings/system', 'lying');
  const built = page.getByText('Signed. Built by GitHub from apowers313/hexodus, commit 5f7a98c, 2027-01-14');
  await expect(built).toBeVisible();
  await expect(page.getByText('Unsigned. Installed by owner@laptop, over SSH, 2027-01-15')).toBeVisible();
  server.update = { ...server.update, running: '0.4.2', newest: undefined, origin: signed };
  await expect(page.getByRole('region', { name: 'Software' })).toContainText('Installed0.4.2');
  await expect(built).toBeVisible();
  server.update = { ...server.update, origin: undefined };
  await expect(page.getByText('Unknown')).toBeVisible();
});
test('says where the operating system is from', async ({ page, open, server }) => {
  await open('/settings/system', 'lying');
  const box = page.getByRole('region', { name: 'Software' });
  await expect(box).toContainText('Operating system fromCame with the SD card');
  const time = '2027-01-14T09:12:00Z';
  const origin = { signed: true, repository: 'apowers313/hexodus', commit: '5f7a98c05f7a98c05f7a98c05f7a98c05f7a98c0', time };
  server.update = { ...server.update, system: { version: '0.5.0', origin } };
  await expect(box).toContainText('Operating system0.5.0');
  await expect(box).toContainText(
    'Operating system fromSigned. Built by GitHub from apowers313/hexodus, commit 5f7a98c, 2027-01-14',
  );
  await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
  // one that its owner made from a folder has no version
  server.update = { ...server.update, system: { origin: { signed: false, by: 'owner@laptop', time } } };
  await expect(box).toContainText('Operating system fromUnsigned. Installed by owner@laptop, 2027-01-14');
  await expect(box).not.toContainText('Operating system0.5.0');
}); // prettier-ignore
test('forgets a known Wi-Fi after one question; what follows is asked in the words of the robot', async ({
  page,
  open,
  server,
}) => {
  server.wifiKnown = ['home-wifi', 'Workshop', 'Attic'];
  await open('/settings/system', 'lying');
  const wifi = page.getByRole('region', { name: 'Wi-Fi' });
  const ask = page.getByRole('dialog');
  const yes = () => ask.getByRole('button', { name: 'Forget' }).click({ delay: 600 });
  const forget = (name: string) => wifi.getByRole('button', { name: `Forget ${name}...` });
  await expect(wifi.getByRole('button', { name: /^Forget/ })).toHaveCount(3);
  await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);

  await forget('Workshop').click();
  await expect(ask).toContainText('To join it again, you need its password.');
  await ask.getByRole('button', { name: 'Cancel' }).click();
  expect(server.wifiKnown).toContain('Workshop');
  await forget('Workshop').click();
  await yes();
  await expect(page.locator('.toast')).toHaveText('Network forgotten');
  await expect(forget('Workshop')).toHaveCount(0);
  expect(server.wifiKnown).toEqual(['home-wifi', 'Attic']);

  await forget('home-wifi').click(); // the robot is in it
  await expect(ask).toContainText('The robot is using this Wi-Fi now.');
  expect(server.wifiKnown).toContain('home-wifi');
  await yes();
  await expect(forget('home-wifi')).toHaveCount(0);
  await forget('Attic').click();
  await expect(ask).toContainText('This is the only Wi-Fi the robot knows.');
  await yes();
  await expect(wifi.getByText('Known networks')).toHaveCount(0);
  expect(server.wifiKnown).toEqual([]);
});
test('signs out only when the robot has answered, and says what it could not do', async ({ page, open, server }) => {
  await open('/settings/security', 'lying');
  const out = page.getByRole('button', { name: 'Sign out' });
  const signIn = page.getByRole('heading', { name: 'Sign in' });
  let answer = () => {};
  const held = new Promise<void>((done) => (answer = done));
  await page.route('**/api/v1/logout', async (route) => {
    await held;
    await route.fulfill({ status: 500, json: { error: { code: 'internal', message: 'Internal error.' } } });
  });
  await out.click();
  await page.waitForTimeout(500);
  await expect(signIn).toHaveCount(0);
  answer();
  await expect(page.locator('.toast')).toHaveText('Internal error.'); // it is signed in as before
  await expect(out).toBeVisible();
  await page.unroute('**/api/v1/logout');

  server.cardFull = true;
  await out.click();
  await expect(signIn).toBeVisible();
  await expect(page.getByRole('alert')).toContainText("the robot couldn't save that: its SD card may be full");
  await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: false, signIn: true })).toEqual([]);
  await page.getByLabel('Password').fill(PASSWORD);
  await page.keyboard.press('Enter');
  await expect(out).toBeVisible();
  server.cardFull = false;
  await out.click();
  await expect(signIn).toBeVisible();
  await expect(page.getByRole('alert')).toHaveCount(0); // what was said then is over
});
test('says what came of looking for an update, and not before it is known', async ({ page, open, server }) => {
  server.update = { ...server.update, newest: undefined };
  server.lookFails = { error: 'no_internet' };
  await open('/settings/system', 'lying');
  const look = page.getByRole('button', { name: 'Check for updates' });
  await look.click();
  await expect(page.getByText('Checking...')).toBeVisible();
  await expect(page.getByRole('alert').filter({ hasText: "Couldn't reach the update server." })).toBeVisible();
  await expect(page.getByText('Up to date')).toHaveCount(0);
  server.lookFails = { error: 'bad_signature', message: 'Signed by GitHub, but built from somebody/hexodus.' };
  await look.click();
  await expect(page.getByRole('alert').filter({ hasText: 'built from somebody/hexodus' })).toBeVisible();
  server.lookFails = {};
  await look.click();
  await expect(page.getByText('Up to date')).toBeVisible();
});
test('changes the password, and says at each field what is wrong', async ({ page, open, server }) => {
  await open('/settings/security', 'lying');
  const [old, next] = [page.getByLabel('Current password'), page.getByLabel('New password')];
  const wrongs = page.getByRole('region', { name: 'Password' }).getByRole('alert');
  await next.fill('short');
  await page.getByRole('button', { name: 'Change password' }).click();
  await expect(wrongs).toHaveText(['Enter the current password', 'Use at least 15 characters']);
  await expect(old).toHaveAttribute('aria-invalid', 'true');
  await expect(page.getByText('5 / 15')).toBeVisible();
  await next.fill('a much longer one 7');
  await old.fill('a guess');
  await page.getByRole('button', { name: 'Change password' }).click();
  await expect(wrongs).toHaveText(['Wrong password']);
  expect(server.password).toBe(PASSWORD);
  await old.fill(PASSWORD);
  await page.getByRole('button', { name: 'Change password' }).click();
  await expect(page.locator('.toast')).toHaveText('Password changed');
  expect(server.password).toBe('a much longer one 7');
});
test('makes, replaces and deletes an application key, and shows each new one once', async ({ page, open, server }) => {
  await open('/settings/security', 'lying');
  const old = page.getByRole('region', { name: 'Programs', exact: true });
  await expect(old).toContainText('Created');
  await page.getByLabel('New key').fill('Gait test');
  await page.getByRole('button', { name: 'Create key' }).click();
  const shown = page.getByRole('dialog', { name: 'Application key: Gait test' });
  await expect(shown.getByLabel('Key')).toHaveValue(/^.{20,}$/);
  await expect(shown.getByRole('button', { name: 'Copy' })).toBeVisible();
  await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
  await page.mouse.click(20, 400); // beside it: the key would be lost
  await expect(shown).toContainText('Shown once.');
  await page.locator('#stop').click(); // STOP is never covered
  await expect.poll(() => server.robot.status).toBe('stopped');
  await shown.getByRole('button', { name: 'Done' }).click();
  await expect(shown).toHaveCount(0);
  await expect(page.getByRole('region', { name: 'Gait test' })).toBeVisible();

  const [make, remove] = [old.getByRole('button', { name: 'Create new key...' }), old.getByRole('button', { name: 'Delete...' })]; // prettier-ignore
  const [one, other] = [await make.boundingBox(), await remove.boundingBox()];
  expect((other?.x ?? 0) - (one?.x ?? 0) - (one?.width ?? 0)).toBeGreaterThanOrEqual(24);
  await make.click();
  await expect(page.getByRole('dialog')).toContainText('Programs using the old key will stop working.');
  await page.getByRole('dialog').getByRole('button', { name: 'Create new key' }).click({ delay: 600 });
  await page.getByRole('dialog', { name: 'Application key: Programs' }).getByRole('button', { name: 'Done' }).click();
  await remove.click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete key' }).click({ delay: 600 });
  await expect(page.locator('.toast')).toHaveText('Key deleted');
  await expect(old).toHaveCount(0);
  expect(server.keys.map((key) => key.name)).toEqual(['Gait test']);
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
  await page.getByRole('button', { name: 'Allow for 10 min' }).click();
  await expect.poll(() => robot.permission?.client).toBe(assistant.id);
});
test('six groups are six tabs; what cannot be done now is dimmed and says why', async ({ page, open }) => {
  await open('/settings', 'standing');
  await keepStanding(page);
  await expect(page.getByRole('tab')).toHaveText([
    'This device', 'Robot', 'Safety', /^System\s*Update available$/, 'Security', 'Maintenance',
  ]); // prettier-ignore
  const walk = page.getByRole('group', { name: 'Walk joystick' });
  await expect(walk.getByRole('button')).toHaveText(['Left', 'Right']);
  await page.getByRole('tab', { name: 'System' }).click();
  await expect(page).toHaveURL(/\/settings\/system$/);
  const [restart, off] = [page.getByRole('button', { name: 'Restart programs' }), page.getByRole('button', { name: 'Shut down...' })]; // prettier-ignore
  await expect(page.locator('.wifi tbody tr').first()).toBeVisible(); // it stands above the two and moves them as it comes
  for (const button of [restart, off, page.getByRole('button', { name: 'Update...' })]) {
    await expect(button).toHaveAttribute('aria-disabled', 'true');
    await button.click({ force: true });
    await expect(page.locator('.toast')).toHaveText('Lie down and turn off the motors first');
  }
  const [left, right] = [await restart.boundingBox(), await off.boundingBox()];
  expect((right?.x ?? 0) - (left?.x ?? 0) - (left?.width ?? 0)).toBeGreaterThanOrEqual(24);
});
test('what is long stands closed: the ranges of the joints and the settings file', async ({ page, open }) => {
  await open('/settings/safety', 'lying');
  const joint = page.getByText('Left front hip (servo 5)');
  await expect(joint).toBeHidden();
  await page.getByText('Joint ranges').click();
  await expect(joint).toBeVisible();
  await page.getByRole('tab', { name: 'Robot' }).click();
  await expect(page.getByText('speed.x')).toBeHidden();
  await page.getByText('Settings file (read only)').click();
  await expect(page.getByText('speed.x')).toBeVisible();
  await expect(page.getByText(/^limits\.joints/)).toHaveCount(1); // one row, not one of each joint
});
test('keeps the screen awake only where that is wanted', async ({ page, open }) => {
  await page.addInitScript(() => {
    const asked: string[] = [];
    Object.assign(window, { asked });
    const request = (what: string) => {
      asked.push(what);
      return Promise.resolve({ release: () => Promise.resolve() });
    };
    Object.defineProperty(navigator, 'wakeLock', { value: { request }, configurable: true });
  });
  const asked = () => page.evaluate(() => (window as unknown as { asked: string[] }).asked.length);
  await open('/settings/device', 'lying');
  await page.getByRole('switch', { name: 'Keep screen awake' }).click();
  await open('/', 'standing');
  await keepStanding(page);
  expect(await asked()).toBe(0);
  await page.evaluate(() => localStorage.removeItem('awake'));
  await open('/', 'standing');
  await keepStanding(page);
  await expect.poll(asked).toBe(1);
});
test.describe('on a narrow screen', () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });
  test('Settings is a list of the six groups, each with a line of its state', async ({ page, open }) => {
    await open('/settings', 'lying');
    const list = page.locator('.settings .line');
    await expect(list).toHaveText([
      /^This device.*This laptop, Keyboard$/, /^Robot.*Battery warning 10%, lies down after 10 s$/,
      /^Safety.*Rules and limits, about STOP$/, /^System.*Update available.*0\.4\.1, update available, Wi-Fi/,
      /^Security.*Password, 1 application key$/, /^Maintenance.*Last check: no problems$/,
    ]); // prettier-ignore
    await expect(page.locator('main select')).toHaveCount(0);
    await list.nth(3).tap();
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('System');
    await expect(page.getByRole('button', { name: 'Check for updates' })).toBeVisible();
    await expect(page.getByRole('tab')).toHaveCount(0);
    await page.getByRole('button', { name: 'Settings', exact: true }).tap();
    await expect(list).toHaveCount(6);
  });
});
