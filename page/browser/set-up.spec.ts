import type { Page } from '@playwright/test';
import type { FakeServer } from '../fake/server.ts';
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, test } from './setup.ts';

const CHOSEN = 'four long words here';
const LONG = 'W'.repeat(32);
const layout = (page: Page, signIn = true) => page.evaluate(faultsOfLayout, { zoomed: false, signIn });
const begin = async (page: Page, server: FakeServer, way: 'code' | 'own_wifi' | 'closed') => {
  server.open = false;
  server.setup = way;
  await page.goto(server.url);
};

for (const [width, height] of [
  [1280, 720],
  [1920, 1080],
] as const)
  test(`the first setup fits into ${width} x ${height}, also with long names`, async ({ page, server }) => {
    await page.setViewportSize({ width, height });
    server.robot.info = { ...server.robot.info, name: `robot-${'a'.repeat(26)}` };
    server.wifiList = [LONG, 'a name with spaces', 'x'].map((name) => ({ name, signal: -60, kind: 'password' }));
    server.wifiList.push({ name: LONG.toLowerCase(), signal: -80, kind: 'user_name' });
    await begin(page, server, 'code');
    await expect(page.getByLabel('Code')).toBeFocused();
    expect(await layout(page)).toEqual([]);
    server.setup = 'own_wifi';
    await page.reload();
    await page.getByRole('row', { name: LONG }).first().click();
    await expect(page.getByLabel(`Password of "${LONG}"`)).toBeVisible();
    expect(await layout(page)).toEqual([]);
    server.setup = 'closed';
    await page.reload();
    await expect(page.getByRole('heading', { name: 'Setup is closed' })).toBeVisible();
    expect(await layout(page)).toEqual([]);
  });

test('a suggested password can be read whole in a narrow window', async ({ page, server }) => {
  await begin(page, server, 'code');
  for (const width of [320, 390, 640, 1280]) {
    await page.setViewportSize({ width, height: 700 });
    await page.getByRole('button', { name: 'Suggest one' }).click();
    const field = page.getByLabel('Password for this robot');
    // one of usual length, and where a window has the usual width of a small device a long one with wide letters
    await field.fill(width < 390 ? 'parsley-pecan-ticket-measure' : 'parsley-mushroom-ticket-measure');
    expect(await field.evaluate((el) => el.scrollWidth - el.clientWidth), `at ${width}`).toBeLessThanOrEqual(0);
    expect(await layout(page), `at ${width}`).toEqual([]);
  }
});
test('with the code on the display, a password is chosen and this computer is signed in', async ({ page, server }) => {
  await begin(page, server, 'code');
  const [code, password] = [page.getByLabel('Code'), page.getByLabel('Password for this robot')];
  const send = page.getByRole('button', { name: 'Set up' });
  await send.click();
  await expect(page.getByRole('alert')).toHaveText("Enter the code from the robot's display");
  await code.fill('aaaa-aaaa');
  await password.fill('too short');
  await send.click();
  await expect(page.getByRole('alert')).toHaveText('The password needs at least 15 characters');
  await expect(page.getByText('9 / 15')).toBeVisible();
  await expect(password).toHaveAttribute('type', 'text'); // shown as typed
  await page.getByRole('button', { name: 'Hide' }).click();
  await expect(password).toHaveAttribute('type', 'password');
  await page.getByRole('button', { name: 'Suggest one' }).click();
  await expect(password).toHaveValue(/^[a-z]+(-[a-z]+){3}$/);
  await expect(password).toHaveAttribute('type', 'text');
  await password.fill(CHOSEN);
  await send.click();
  await expect(page.getByRole('alert')).toHaveText('That is not the code on the display.');
  await expect(password).toHaveValue(CHOSEN);
  await code.fill(server.code);
  await send.click();
  await expect(page.getByRole('heading', { name: 'Before the first use' })).toBeVisible();
  expect(server.password).toBe(CHOSEN);
  expect(page.url()).not.toContain(server.code);
});

test('the keyboard alone sets the robot up', async ({ page, server }) => {
  await begin(page, server, 'own_wifi');
  await expect(page.getByText(server.wifiCode)).toBeVisible();
  await page.getByLabel('Password for this robot').focus();
  await page.keyboard.type(CHOSEN);
  await page.keyboard.press('Tab'); // Hide
  await page.keyboard.press('Tab'); // Suggest one
  await page.keyboard.press('Tab'); // the list
  await page.keyboard.press('Space');
  await expect(page.getByRole('row', { name: 'Home' })).toContainText('Chosen');
  await page.keyboard.press('Tab'); // networks that cannot be joined are passed over
  await expect(page.getByRole('button', { name: 'Other network...' })).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(page.getByLabel('Password of "Home"')).toBeFocused();
  await page.keyboard.type(server.wifiPassword);
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: "Now watch the robot's display" })).toBeVisible();
  await expect(page.getByRole('link')).toHaveAttribute('href', `https://${server.robot.info.name}.local`);
  expect(await layout(page)).toEqual([]);
  expect(server.password).toBe(CHOSEN);
});

test('a wrong Wi-Fi password is told, and only that is typed again', async ({ page, server }) => {
  await begin(page, server, 'own_wifi');
  for (const [name, why] of [
    ['School-Staff', 'Needs a user name'],
    ['Cafe', 'Open network, not supported'],
  ] as const) {
    await expect(page.getByRole('row', { name })).toContainText(why);
    await page.getByRole('row', { name }).click();
    await expect(page.getByRole('main').getByLabel(/^Password of/)).toHaveCount(0);
  }
  await page.getByLabel('Password for this robot').fill(CHOSEN);
  await page.getByRole('button', { name: 'Set up' }).click();
  await expect(page.getByRole('alert')).toHaveText('Choose a Wi-Fi');
  await page.getByRole('row', { name: 'Home' }).click();
  await page.getByLabel('Password of "Home"').fill('not this one');
  await page.getByRole('button', { name: 'Set up' }).click();
  await expect(page.getByRole('heading', { name: "Now watch the robot's display" })).toBeVisible();
  // the robot comes back with its own Wi-Fi, and the page by itself
  await expect(page.getByRole('alert')).toHaveText(
    'The robot could not join "Home": the password of the Wi-Fi seems to be wrong. Type it again.',
  );
  await expect(page.getByText('Your password is saved.')).toBeVisible();
  await page.getByRole('row', { name: 'Home' }).click();
  await page.getByLabel('Password of "Home"').fill(server.wifiPassword);
  await page.getByRole('button', { name: 'Set up' }).click();
  await expect.poll(() => server.setup).toBeUndefined();
  expect(server.password).toBe(CHOSEN);
});

test('a Wi-Fi that hides its name is typed', async ({ page, server }) => {
  await begin(page, server, 'own_wifi');
  await page.getByLabel('Password for this robot').fill(CHOSEN);
  await page.getByRole('button', { name: 'Other network...' }).click();
  await page.getByRole('button', { name: 'Set up' }).click();
  await expect(page.getByRole('alert')).toHaveText('Enter the name of the Wi-Fi');
  await page.getByLabel('Network name').fill('hidden one');
  await page.getByLabel('Password of "hidden one"').fill(server.wifiPassword);
  const sent = page.waitForRequest((request) => request.method() === 'POST');
  await page.getByRole('button', { name: 'Set up' }).click();
  expect((await sent).postDataJSON()).toMatchObject({ network: 'hidden one', password: CHOSEN });
  await expect(page.getByRole('alert')).toContainText('it was not found');
});

test('who was too slow is sent to the sign-in, and learns why', async ({ page, server }) => {
  await begin(page, server, 'code');
  await page.getByLabel('Code').fill(server.code);
  await page.getByLabel('Password for this robot').fill(CHOSEN);
  await page.route('**/api/v1/setup', (route) => {
    server.setup = undefined;
    return route.fulfill({
      status: 403,
      json: { error: { code: 'not_allowed', message: 'This robot has a password now. Sign in with it.' } },
    });
  });
  await page.getByRole('button', { name: 'Set up' }).click();
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  await expect(page.getByRole('alert')).toHaveText('This robot has a password now. Sign in with it.');
  await page.getByRole('button', { name: 'Forgot password?' }).click();
  await expect(page.getByText('edit the setup file on its SD card')).toBeVisible();
  expect(await layout(page)).toEqual([]);
});

test('a robot on its cable is connected to a Wi-Fi in the settings', async ({ page, open, server }) => {
  server.wifi = undefined;
  await open('/', 'lying');
  await page.getByRole('button', { name: 'Connect', exact: true }).click();
  await expect(page.getByRole('region', { name: 'Wi-Fi' })).toBeVisible();
  await page.getByRole('row', { name: 'Home' }).click();
  await expect(page.getByText('turning the robot off and on brings back the earlier one')).toBeVisible();
  await page.getByLabel('Password of "Home"').fill('not this one');
  await page.getByRole('button', { name: 'Join' }).click();
  await expect(page.getByRole('region', { name: 'Wi-Fi' }).getByRole('alert')).toContainText(
    'the password of the Wi-Fi seems to be wrong',
  );
  expect(await layout(page, false)).toEqual([]);
  await page.getByLabel('Password of "Home"').fill(server.wifiPassword);
  await page.getByRole('button', { name: 'Join' }).click();
  await expect(page.getByText('Connected to "Home". You can unplug the cable.')).toBeVisible();
  await page.goto(server.url);
  await expect(page.getByRole('heading', { name: 'Finish setup' })).toHaveCount(0);
});

test('a standing robot joins no Wi-Fi', async ({ page, open }) => {
  await open('/settings/system', 'standing');
  await page.getByRole('row', { name: 'Home' }).click();
  const join = page.getByRole('button', { name: 'Join' });
  await expect(join).toHaveAttribute('aria-disabled', 'true');
  await join.click({ force: true });
  await expect(page.locator('.toast')).toHaveText('Lie down and turn off the motors first');
});
