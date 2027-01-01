import type { Page } from '@playwright/test';
import { SCENARIOS } from '../fake/scenarios.ts';
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, holdMouse, keepStanding, test, posture, goTo, menuOf } from './setup.ts';

const click = (name: string) => (page: Page) => page.getByRole('button', { name, exact: true }).click();
const all =
  (...jobs: ((page: Page) => Promise<void>)[]) =>
  async (page: Page) => {
    for (const job of jobs) await job(page);
  };
/** Every screen in every situation: what is on it, and what is done before looking. */
const VIEWS: [path: string, state: string, text: string | RegExp, first?: (page: Page) => Promise<void>][] = [
  ['/', 'lying', 'Slide to stand up.'],
  ['/', 'standing', 'Standing', keepStanding],
  ['/', 'standing', 'Lying down in'],
  ['/', 'warm', 'Left front knee is warm, 71 C', keepStanding],
  ['/', 'hot', 'Left front knee overheated'],
  ['/', 'hot', 'Ready at', click('Details')],
  ['/', 'hotAndStopped', 'Clear stop'],
  ['/', 'other', 'Laptop is driving'],
  ['/', 'program', 'gait-test'],
  ['/', 'assistant', 'Assistant is in control until'],
  ['/', 'stopped', 'Clear stop'],
  ['/', 'stoppedElsewhere', 'Turn off motors...', (page) => page.getByRole('button', { name: 'Details' }).click()],
  ['/', 'stoppedAtRobot', 'Stopped at the robot'],
  ['/', 'stoppedLying', 'Clear stop'],
  ['/', 'tilted', 'Support the body and set it on level ground.'],
  ['/', 'levelAgain', 'Clear stop'],
  ['/', 'blocked', 'Stopped: right rear knee is blocked'],
  ['/', 'legFailed', 'Lying'],
  ['/', 'restarted', 'Clear stop'],
  ['/', 'batteryLow', '10.4 V', keepStanding],
  ['/', 'batteryTooLow', '9.9 V', keepStanding],
  ['/', 'batteryEmpty', '9.5 V'],
  ['/', 'powerOff', 'Servo power'],
  ['/', 'noBoard', "The control board doesn't answer"],
  ['/', 'noBoard', 'Strong'], // signal, computer, camera and lidar go on
  ['/lidar', 'noBoard', 'Scan rate'],
  ['/camera', 'noBoard', 'Distance at center'],
  ['/', 'mistake', 'Settings file has an error in line 12'],
  ['/drive', 'lying', 'Slide to stand up.'],
  ['/drive', 'standing', 'Tilt forward', keepStanding],
  ['/drive', 'standing', 'STOP while it moves or another has control', all(keepStanding, click('Keyboard shortcuts'))],
  ['/drive', 'aside', /Camera looks \d+ deg left/, keepStanding],
  ['/drive', 'standing', 'Walking forward', all(keepStanding, (page) => holdMouse(page, 'Walk forward'))],
  ['/drive', 'standing', 'Step 1 of 10', all(keepStanding, click('10'), click('Walk forward'))],
  ['/drive', 'videoPaused', 'Video paused.', keepStanding],
  ['/drive', 'noVideo', 'No video'],
  ['/drive', 'other', 'Laptop is driving'],
  ['/drive', 'stopped', 'Clear stop'],
  ['/camera', 'lying', 'Distance at center'],
  ['/camera', 'lying', '5 m', click('Both')],
  ['/camera', 'lying', '5 m', click('Depth')],
  ['/camera', 'videoPaused', 'Video paused.'],
  ['/camera', 'noVideo', 'The sensor is not connected.'],
  ['/servos/limb_yaw', 'lying', 'Wrist turn'],
  ['/servos/limb_yaw', 'standing', 'Arm controls', keepStanding],
  ['/servos', 'wrist', 'Warm', keepStanding],
  ['/servos/gripper', 'lying', '0 to 100% open'],
  ['/servos/limb_yaw', 'other', 'Laptop in control'],
  ['/servos/limb_yaw', 'stopped', 'Turn off arm motors...'],
  ['/servos/rm_lower', 'stopped', "Turn off this leg's motors..."],
  ['/', 'blocked', 'Move the robot free, then clear the stop.'],
  ['/drive', 'standing', 'Nobody is in control.'],
  ['/servos', 'lying', 'Over first limit'],
  ['/servos/rm_lower', 'standing', 'Right middle knee', keepStanding],
  ['/servos/lf_lower', 'warm', 'Walking stops at', keepStanding],
  ['/servos', 'hot', 'Too hot'],
  ['/servos/rm_lower', 'legFailed', 'Warning'],
  ['/lidar', 'lying', /0\.4\d m ahead left/],
  ['/lidar', 'lying', '4 m', click('Zoom out')],
  ['/lidar', 'lidarPaused', 'Lidar paused.'],
  ['/lidar', 'noLidar', 'The sensor is not connected.'],
  ['/computer', 'lying', 'Memory'],
  ['/computer', 'lying', 'Missed cycles'],
  ['/computer', 'noBoard', 'Jetson Nano'],
  ['/sensors', 'lying', 'Acceleration'],
  ['/sensors', 'noBoard', 'IMU motion'],
  ['/media', 'lying', 'Nothing saved yet'],
  ['/media', 'media', "The robot's clock was not set then", (page) => page.getByText('Time not set').click()],
  ['/media', 'media', 'Delete 4...', (page) => page.getByLabel('All').check()],
  ['/media', 'media', 'Recording video', click('Record video')],
  ['/camera', 'lying', 'Picture saved on the robot', click('Take picture')],
  ['/camera', 'lying', 'seconds', click('For a time')],
  ['/camera', 'lying', 'End video', click('Record video')],
  ['/logs/active', 'lying', 'No active faults'],
  ['/logs/active', 'warm', 'Let it cool before walking.', keepStanding],
  ['/logs/faults', 'hot', 'Warning'],
  ['/logs/all', 'lying', 'Download logs'],
  ['/logs/all', 'stoppedElsewhere', 'Stopped from Laptop'],
  ['/settings', 'lying', 'No problems found'],
  ['/settings/check', 'mistake', '1 problem found'],
  ['/settings/rules', 'lying', 'Top walking speed'],
  ['/settings/robot', 'lying', 'speed.x', (page) => page.getByText('All settings in').click()],
  ['/settings/rules', 'lying', 'From (deg)', (page) => page.getByText('How far each joint moves').click()],
  ['/battery', 'lying', 'Page not found'],
  ['/settings/sounds', 'lying', 'It lies down to sleep'],
  ['/settings/update', 'lying', 'Version 0.4.2 is available'],
  ['/settings/update', 'standing', 'The robot must lie with its motors off.', keepStanding],
  ['/settings/password', 'lying', 'At least 15 characters'],
  ['/settings/key', 'lying', 'Make new key...'],
  ['/settings/computer', 'lying', 'Appearance'],
  ['/settings/logs', 'lying', 'One file with the last 7 days'],
  ['/settings/stop', 'lying', 'It is not an emergency stop.'],
  ['/settings/level', 'lying', 'Set level'],
  ['/', 'lying', 'Wrist turn', click('Temperatures')],
];
VIEWS.forEach(([path, state, text, first], i) => {
  test(`${i + 1}. ${path}, ${state}, says "${String(text)}"`, async ({ page, open }) => {
    await open(path, state);
    await first?.(page);
    await expect(page.getByText(text).filter({ visible: true }).first()).toBeVisible();
    if (state === 'standing' && !first) return; // it lies down meanwhile
    for (const [width, height] of [
      [1440, 856],
      [1024, 724],
      [1920, 1036],
      [360, 256],
    ] as const) {
      if (width !== 1440) await page.setViewportSize({ width, height });
      await page.waitForTimeout(150);
      expect
        .soft(await page.evaluate(faultsOfLayout, { zoomed: width === 360, signIn: false }), `at ${width} x ${height}`)
        .toEqual([]);
    }
    await page.mouse.up();
  });
});

test('Servos tells of the warmest servo, and marks the one with a fault', async ({ page, open, server }) => {
  const { robot } = server;
  await open('/servos', 'standing');
  const chosen = page.locator('.grid [aria-pressed=true]');
  await expect(page.locator('.headrow')).toContainText(/Warmest .* \d+ C\s*Over limit 0/);
  const name = (await chosen.getAttribute('aria-label')) ?? '';
  await expect(page.locator('.headrow')).toContainText(name.replace(/,.*/, ''));
  await expect(page.locator('.pickline')).toHaveCount(0); // nobody chose it: no servo is marked on the robot
  robot.heat(name.startsWith('Right rear hip') ? 'lf_hip' : 'rr_hip', 65);
  await expect(page.getByRole('button', { name: /hip, 65 C$/ })).toBeVisible();
  await expect(chosen).toHaveAttribute('aria-label', new RegExp(`^${name.replace(/,.*/, '')},`)); // it stays
  robot.fail('rm_lower');
  await expect(chosen).toHaveAttribute('aria-label', /^Right middle knee/);
  await expect(page.locator('.pickline')).toHaveCount(1);
});

test('Temperatures shows every servo by color, number and sign', async ({ page, open, server }) => {
  const { robot } = server;
  await open('/', 'lying');
  await page.getByRole('button', { name: 'Temperatures' }).click();
  robot.info.joints.forEach((j) => robot.heat(j.name, 50));
  robot.heat('lf_hip', 20);
  robot.heat('lm_upper', 71);
  robot.heat('rr_lower', 81);
  robot.heat('limb_elbow', 56); // the servos at the end of the arm may get less hot
  const button = (name: string | RegExp) => page.locator('.heat').getByRole('button', { name });
  await expect(page.locator('.heat .said')).toHaveCount(24);
  await expect(page.locator('.heat .said.warning')).toHaveText('81');
  await expect(page.locator('.bodybox .said.caution')).toHaveText('71');
  await expect(page.locator('.armrow .said.caution')).toHaveText('56');
  const disc = (n: number) => page.locator('.heat .sv').filter({ has: page.getByText(String(n), { exact: true }) }).locator('.disc'); // prettier-ignore
  await expect(disc(5)).toHaveCSS('fill', 'rgb(90, 110, 255)');
  await expect(disc(21)).toHaveCSS('fill', 'rgb(207, 84, 116)'); // the elbow may get 65 C
  await expect(disc(14)).toHaveCSS('fill', 'rgb(235, 65, 50)');
  await expect(button('Servo 5, left front hip, 20 C')).toBeVisible();
  await expect(button(/^Servo 21, elbow, 56 C/)).toBeVisible();
  // the choice stays, and a click opens the servo
  await goTo(page, 'Logs');
  await page.goBack();
  await button(/^Servo 14, /).click();
  await expect(page.getByRole('heading', { name: 'Right rear knee' })).toBeVisible();
  await page.goBack();
  // no value is no color
  robot.info.joints.forEach((_, i) => (robot.temperature[i] = null));
  await expect(page.locator('.heat .said').first()).toHaveText('?');
  await expect(page.locator('.heat .sv.unknown')).toHaveCount(24);
});
test("the browser's Back goes through the screens", async ({ page, open }) => {
  await open('/', 'standing');
  await keepStanding(page);
  const at = (name: string) => expect(page).toHaveTitle(new RegExp(`^${name} - `));
  const screens = ['Drive', 'Servos', 'Camera', 'Media', 'Lidar', 'Sensors', 'Logs', 'Settings'];
  for (const name of screens) await goTo(page, name);
  await page.getByRole('button', { name: 'Safety rules' }).click();
  await page.goBack();
  await expect(page.getByRole('heading', { name: 'System check' })).toBeVisible();
  for (const name of [...screens.slice(0, -1).reverse(), 'Home']) {
    await page.goBack();
    await at(name);
  }
  await page.goForward();
  await at('Drive');
  // looking at one servo after the other is no step
  await goTo(page, 'Servos');
  for (const k of [0, 8, 17, 18, 23]) await page.locator('.grid td button').nth(k).click();
  await expect(page).toHaveURL(/\/servos\/gripper$/);
  await page.goBack();
  await at('Drive');
  // what is open closes, and what moves is let go
  await page.locator('.bar .bt').click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.goBack();
  await at('Home');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.goForward();
  await page.keyboard.down('w');
  await expect(page.locator('.bar')).toContainText('Walking forward');
  await page.goBack();
  await at('Home');
  await expect(page.locator('.bar')).not.toContainText('Walking forward');
  await page.keyboard.up('w');
  await page.goForward();
  await page.reload();
  await at('Drive');
  await page.goBack();
  await at('Home');
});
test('Sensors has the computer as a section, with all of its tables open', async ({ page, open, server }) => {
  await open('/', 'lying');
  await expect(page.locator('.bar .bt')).toContainText('%');
  expect(server.metersAsked).toBe(0); // measured only while somebody looks
  await open('/sensors', 'lying');
  for (const name of [/^CPU: \d+%/, /^Memory: 48%/, /^GPU: \d+%/, /^Temperature: CPU \d\d C/])
    await expect(page.getByRole('button', { name })).toBeVisible();
  const row = (table: string, name: string) =>
    page
      .getByRole('table', { name: table })
      .getByRole('row')
      .filter({ has: page.getByRole('rowheader', { name }) });
  await expect(row('Sensor data', 'Camera')).toHaveText('Camera-Not in use');
  await expect(row('Sensor data', 'IMU')).toHaveText('IMU113.6Now');
  await expect(row('IMU motion', 'Acceleration')).toHaveText(/^Acceleration \(m\/s2\)-?\d\.\d-?\d\.\d9\.\d$/);
  await expect(row('Safety program', 'Servo timeouts')).toHaveText('Servo timeouts17');
  await expect(row('Programs', 'Web server')).toHaveText('Web server221180');
  await expect(page.getByText(/^Charge\d+%$/)).toBeVisible();
  await page.getByRole('button', { name: /^Temperature/ }).click();
  await expect(page.getByRole('dialog')).toContainText(/Warmest zoneCPU.*Normal40 C to 75 C.*Shuts down at97 C/);
  await page.getByRole('button', { name: 'Close' }).click();
  server.measured = { slowed: true, temperature: 90 };
  await expect(page.getByRole('button', { name: /^CPU: .* Throttled/ })).toBeVisible();
  await expect(page.getByRole('button', { name: /^Temperature: CPU 90 C. Too hot/ })).toBeVisible();
  await expect.poll(() => page.locator('.meter .graph .now').first().getAttribute('d')).toMatch(/^M.*L/);
  server.robot.stalled.set('scan', null);
  await expect(row('Sensor data', 'Lidar')).toContainText('Not responding');
  await page.getByRole('button', { name: 'Timeouts by servo' }).click();
  await expect(page).toHaveURL(/\/servos$/);
});
test('on a phone one press brings Computer to the top, and its old address opens there', async ({ page, open }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await open('/sensors', 'lying');
  const top = () =>
    page.evaluate(() => {
      const [main, section] = ['main', '#computer'].map(
        (s) => document.querySelector(s)?.getBoundingClientRect().top ?? NaN,
      );
      return Math.round((section ?? NaN) - (main ?? NaN));
    });
  await expect(page.locator('.meter')).toHaveCount(4);
  expect(await top()).toBeGreaterThan(200);
  await page.getByRole('button', { name: 'Computer', exact: true }).click();
  await expect.poll(top).toBeLessThan(40);
  await page.goto(new URL('/computer', page.url()).href);
  await expect.poll(top).toBeLessThan(40);
  await expect(page.locator('.meter')).toHaveCount(4);
  expect(await top()).toBeLessThan(40);
});

test('the strip shows servo, signal and battery on every screen, and says what each is', async ({
  page,
  open,
  server,
}) => {
  const { robot } = server;
  await open('/drive', 'lying');
  const bar = page.locator('.bar');
  const dialog = page.getByRole('dialog');
  const close = () => page.getByRole('button', { name: 'Close' }).click();
  await expect(bar.getByRole('button', { name: /^Battery 4\d%$/ })).toBeVisible();
  robot.volts = 12.05;
  await bar.getByRole('button', { name: 'Battery 81%' }).click();
  await expect(dialog).toContainText('81%, 12.1 V');
  await expect(dialog).toContainText('Walking stops at');
  await bar.getByRole('button', { name: 'Battery 81%' }).click(); // the same button closes it
  await expect(dialog).toHaveCount(0);
  await bar.getByRole('button', { name: /^Signal: Strong, \d+ ms$/ }).click();
  await expect(dialog).toContainText(/Wi-Fi strength-54 dBm.*Latency\d+ ms.*Networkhome-wifi/);
  await expect(dialog).not.toContainText('Limited by');
  await close();
  // the one nearest to its own limit, not the hottest one
  robot.heat('lf_lower', 60);
  robot.heat('limb_elbow', 54);
  await bar.getByRole('button', { name: 'Warmest servo 54 C' }).click();
  await expect(dialog).toContainText(/WarmestElbow.*Arm rests at.*55 C.*65 C/);
  await page.getByRole('button', { name: 'Open Servos' }).click();
  await expect(page).toHaveURL(/\/servos\/limb_elbow$/);
  robot.heat('limb_elbow', 58); // then the count of faults says it, and nothing says it twice
  await expect(bar.locator('.fl')).toHaveAccessibleName('1 active fault');
  await expect(bar.locator('.ht')).toHaveCount(0);
  await bar.locator('.fl').click();
  await expect(page).toHaveURL(/\/logs\/active$/);
});
test('the line opens its fault under Logs', async ({ page, open }) => {
  await open('/', 'warm');
  await keepStanding(page);
  await page.locator('.msg .msgmain').click();
  await expect(page).toHaveURL(/\/logs\/active$/);
  await expect(page.getByRole('heading', { name: 'Left front knee is warm' })).toBeVisible();
});

test('Logs opens on what is wrong now, and its filters divide the rest', async ({ page, open, server }) => {
  const { robot } = server;
  await open('/logs', 'warm');
  const tab = (name: string | RegExp) => page.getByRole('tab', { name });
  await expect(tab(/^Active faults/)).toHaveAttribute('aria-selected', 'true');
  await expect(tab(/^Active faults/)).toHaveText('Active faults1');
  const entries = page.locator('.entry');
  await expect(entries).toHaveCount(1);
  await expect(entries.first()).toHaveText(/^\d\d:\d\d:\d\dCautionRobotLeft front knee is warm \(71 C\)Active$/);
  const chosen = page.getByRole('region', { name: 'Chosen entry' });
  await expect(chosen).toContainText(
    /What to doLet it cool before walking\.LevelCautionActive since\d\d:\d\d:\d\dOccurrences1/,
  );
  robot.heat('lf_lower', 50);
  await expect(page.getByText('No active faults')).toBeVisible();
  await tab(/^Faults/).click();
  await expect(entries.first()).toContainText(/Until \d\d:\d\d:\d\d$/);
  await page.locator('#stop').click();
  await expect.poll(() => robot.status).toBe('stopped');
  await tab('Stops').click();
  await expect(entries.first()).toContainText(/StopThis browserStopped/);
  await expect(entries.filter({ hasText: 'Caution' })).toHaveCount(0);
  await tab('All').click();
  await expect(entries.filter({ hasText: 'Caution' })).toHaveCount(1);
  await entries.filter({ hasText: 'Caution' }).click();
  await expect(chosen.getByRole('heading', { level: 2 })).toHaveText('Left front knee is warm (71 C)');
  await chosen.getByRole('button', { name: 'View leg' }).click();
  await expect(page).toHaveURL(/\/servos\/lf_lower$/);
});

test('over a weak Wi-Fi the questions about the computer do not pile up', async ({ page, open }) => {
  let [waiting, most, asked] = [0, 0, 0];
  await page.route('**/api/v1/computer', async (route) => {
    asked++;
    most = Math.max(most, ++waiting);
    await new Promise((done) => setTimeout(done, 3000));
    waiting--;
    await route.continue().catch(() => undefined); // the page may be closed by then
  });
  await open('/sensors', 'lying');
  await expect.poll(() => asked, { timeout: 15_000 }).toBeGreaterThan(2);
  expect(most).toBe(1);
});

test('Robot settings puts a text on the small display', async ({ page, open, server }) => {
  await open('/settings/robot', 'lying');
  await page.getByLabel('Text').fill('Hello');
  await page.getByRole('button', { name: 'Show text' }).click();
  await expect(page.locator('.toast')).toHaveText('Sent to the display');
  expect(server.displayed).toEqual(['Hello']);
});

test('dark, light and more contrast all keep text readable', async ({ page, open }) => {
  await open('/settings/computer', 'lying');
  for (const look of ['Dark', 'Light']) {
    await page.getByRole('button', { name: look, exact: true }).click();
    const [ink, ground] = await page.evaluate(() => {
      const light = (color: string) => {
        const [r = 0, g = 0, b = 0] = (color.match(/[\d.]+/g) ?? [])
          .map(Number)
          .map((v) => (v / 255 <= 0.03928 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4));
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
      };
      const job = document.querySelector('.job') ?? document.body;
      return [light(getComputedStyle(job).color), light(getComputedStyle(job).backgroundColor)];
    });
    expect((Math.max(ink, ground) + 0.05) / (Math.min(ink, ground) + 0.05)).toBeGreaterThan(7);
    expect(ground < 0.2).toBe(look === 'Dark');
  }
  await page.getByRole('switch', { name: 'More contrast' }).click();
  await expect(page.getByRole('switch', { name: 'More contrast' })).toBeChecked();
});

test.describe('a robot with eight servos and nothing else', () => {
  test.use({ folder: '../../tests/robots/small/' });
  test('shows what it has and no more', async ({ page, open }) => {
    await open('/', 'standing');
    const names = await (await menuOf(page)).getByRole('button').allInnerTexts();
    expect(names).toEqual(['Home', 'Servos', 'Sensors', 'Logs', expect.stringMatching(/^Settings/)]);
    await expect(page.locator('.bar .bt')).toHaveCount(0);
    await keepStanding(page);
    expect(await page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
    await goTo(page, 'Servos');
    await expect(page.getByRole('button', { name: /^Back right lift/ })).toBeVisible();
    expect(await page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
    await page.goto(new URL('/drive', page.url()).href);
    await expect(page.getByText('This robot has no legs')).toBeVisible();
  });
});
for (const parts of [['camera'], ['scan'], ['scan', 'camera']])
  test(`Drive without ${parts.join(' and ')} leaves no hole`, async ({ page, open, server }) => {
    const { info } = server.robot;
    info.sensors = info.sensors.filter((s) => !parts.includes(s.name));
    await open('/drive', 'standing');
    await keepStanding(page);
    const width = async (what: string) => (await page.locator(what).boundingBox())?.width ?? 0;
    expect(await page.locator('.drive .pane').count()).toBe(3 - parts.length);
    let sum = 0;
    for (const pane of await page.locator('.drive .pane').all()) sum += (await pane.boundingBox())?.width ?? 0;
    expect(Math.abs(sum - (await width('.drive')))).toBeLessThan(4); // the lines between them
    expect(await page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
  });

test('shows on a picture where the Stop button of the robot is', async ({ page, open, server }) => {
  await open('/settings/stop', 'lying');
  const { outline, places } = server.robot.info;
  expect(places?.stop_button).toBeDefined();
  const body = await page.locator('.where .deck').boundingBox();
  const mark = await page.locator('.where .here').boundingBox();
  if (!body || !mark || !places?.stop_button) throw new Error();
  const wide = Math.max(...outline.map(([, y]) => y)) * 2;
  const right = (mark.x + mark.width / 2 - body.x) / body.width;
  expect(right).toBeCloseTo(0.5 - places.stop_button[1] / wide, 1);
});

for (const [width, height] of [
  [1366, 640],
  [1280, 600],
  [1280, 720],
] as const)
  test(`Home shows what can be done now without a scroll, at ${width} x ${height}`, async ({ page, open }) => {
    await page.setViewportSize({ width, height });
    await open('/', 'lying');
    const stand = posture(page);
    await expect(stand).toBeInViewport({ ratio: 1 });
    await page.getByRole('button', { name: 'Temperatures' }).click();
    await expect(stand).toBeInViewport({ ratio: 1 });
    await expect(page.getByText('Degrees Celsius')).toBeInViewport({ ratio: 1 });
  });
test('Home shows what can be done now under a banner too', async ({ page, open }) => {
  await page.setViewportSize({ width: 1280, height: 600 });
  await open('/', 'standing');
  await expect(page.getByRole('button', { name: 'Keep standing' })).toBeVisible();
  await expect(posture(page)).toBeInViewport({ ratio: 1 });
});

test('every screen has its own title and one main heading', async ({ page, open, server }) => {
  const { name } = server.robot.info;
  for (const [path, title, heading = title] of [
    ['/', 'Home'],
    ['/drive', 'Drive'],
    ['/camera', 'Camera'],
    ['/servos', 'Servos'],
    ['/lidar', 'Lidar'],
    ['/sensors', 'Sensors'],
    ['/media', 'Media'],
    ['/logs', 'Logs'],
    ['/computer', 'Sensors'],
    ['/settings', 'System check'],
    ['/settings/sounds', 'Sounds'],
  ] as const) {
    await open(path, 'warm');
    await expect(page).toHaveTitle(`${title} - ${name} - Hexodus`);
    await expect(page.getByRole('heading', { level: 1 })).toHaveText([heading]);
  }
});

test('Tilt, Battery and Signal open the screen that shows them', async ({ page, open }) => {
  await open('/', 'lying');
  for (const [name, shown, to] of [
    ['Tilt', 'Forward', /\/sensors$/],
    ['Battery', 'Lowest, last 60 s', /\/sensors$/],
    ['Signal', 'Disconnects', /\/computer$/],
  ] as const) {
    await page.locator('.parts').getByRole('button', { name, exact: true }).click();
    await expect(page).toHaveURL(to);
    await expect(page.getByText(shown, { exact: true })).toBeInViewport();
    await page.goBack();
  }
  await page.locator('.bar .bt').click();
  await expect(page.getByRole('dialog')).toContainText('Warns below10%');
  await page.getByRole('button', { name: 'Open Sensors' }).click();
  await expect(page).toHaveURL(/\/sensors$/);
});

test('an address that names nothing says so', async ({ page, open }) => {
  await open('/battery', 'lying');
  for (const [path, text] of [
    ['/battery', 'Page not found'],
    ['/settings/nonsense', 'Page not found'],
    ['/logs/nonsense', 'Page not found'],
    ['/servos/nonsense', 'Servo not found'],
  ] as const) {
    await page.goto(new URL(path, page.url()).href);
    await expect(page.getByText(text)).toBeVisible();
  }
  await page.getByRole('main').getByRole('button', { name: 'Home' }).click();
  await expect(posture(page)).toBeVisible();
});

test('an old address leads to the screen that took its place', async ({ page, open, server }) => {
  await open('/', 'lying');
  for (const [from, to, says] of [
    ['/legs', '/servos', 'Left front'],
    ['/legs/lf_hip', '/servos/lf_hip', 'Walking stops at'],
    ['/arm', '/servos/limb_yaw', 'Base turn'],
    ['/limb/gripper', '/servos/gripper', '0 to 100% open'],
    ['/faults', '/logs/active', 'No active faults'],
    ['/log', '/logs/all', 'Download logs'],
  ] as const) {
    await page.goto(server.url + from);
    await expect(page.getByRole('main').getByText(says).filter({ visible: true }).first()).toBeVisible();
    await expect(page).toHaveURL(server.url + to);
  }
});
test('the two screens of a pair have an entry each, and a tab each in the place of the title', async ({
  page,
  open,
}) => {
  await open('/lidar', 'lying');
  for (const [name, path, other, says] of [
    ['Camera', '/camera', 'Media', 'Take picture'],
    ['Media', '/media', 'Camera', 'Nothing saved yet'],
  ] as const) {
    await goTo(page, name);
    await expect(page).toHaveURL(new RegExp(`${path}$`));
    await expect(page.getByText(says).first()).toBeVisible();
    await expect(page.getByRole('tab', { selected: true })).toHaveText(name);
    await expect(page.locator('.nav [aria-current]')).toHaveText(name);
    await page.getByRole('tab', { name: other }).click();
    await expect(page.locator('.nav [aria-current]')).toHaveText(other);
  }
});

test('the state says what it means', async ({ page, open }) => {
  await open('/lidar', 'lying');
  const dialog = page.getByRole('dialog');
  await page.locator('.bar .st strong').click();
  await expect(dialog).toContainText('The robot is lying down. Its joints move freely.');
  await page.getByRole('button', { name: 'Close' }).click();
});

test('the menu stands beside the screen where there is room, and stays as it was left', async ({ page, open }) => {
  await open('/lidar', 'lying');
  const menu = page.getByRole('navigation', { name: 'Screens' });
  const button = page.getByRole('button', { name: 'Menu' });
  await expect(menu).toBeVisible();
  await button.click();
  await expect(menu).toHaveCount(0);
  await page.reload();
  await expect(page.locator('.bar .st')).toBeVisible();
  await expect(menu).toHaveCount(0);
  await expect(button).toHaveAttribute('aria-expanded', 'false');
  await button.click();
  await expect(menu).toBeVisible();
});
for (const [width, height, path] of [
  [1440, 900, '/'],
  [844, 390, '/lidar'],
  [390, 844, '/lidar'],
  [640, 360, '/'],
] as const)
  test(`the menu lies over the screen at ${width} x ${height} of ${path}, whole and under the line`, async ({
    page,
    open,
    server,
  }) => {
    await page.setViewportSize({ width, height });
    await open(path, 'stopped');
    const menu = page.getByRole('navigation', { name: 'Screens' });
    const button = page.getByRole('button', { name: 'Menu' });
    await expect(menu).toHaveCount(0);
    for (const close of [
      () => button.click(),
      () => page.keyboard.press('Escape'),
      () => page.mouse.click(width - 20, height - 20),
    ]) {
      await button.click();
      await expect(button).toHaveAttribute('aria-expanded', 'true');
      await expect(menu.getByRole('button')).toHaveCount(9);
      for (const entry of await menu.getByRole('button').all()) await expect(entry).toBeInViewport({ ratio: 1 });
      const [line, list] = [await page.locator('.msg').boundingBox(), await menu.boundingBox()];
      expect(list?.y).toBeCloseTo((line?.y ?? 0) + (line?.height ?? 0), 0);
      await close();
      await expect(menu).toHaveCount(0);
    }
    expect(server.robot.status).toBe('stopped');
  });
test('the menu marks the screen of a part with a fault, and counts the faults at Logs', async ({ page, open }) => {
  await open('/lidar', 'hot');
  const menu = page.getByRole('navigation', { name: 'Screens' });
  await expect(menu.getByRole('button', { name: 'Servos' }).locator('.s-warning')).toBeVisible();
  await expect(menu.getByRole('button', { name: 'Lidar' }).locator('.sign')).toHaveCount(0);
  await expect(menu.getByRole('button', { name: 'Logs 1 active' })).toBeVisible();
  await expect(menu.getByRole('button', { name: 'Settings Update available' })).toBeVisible();
});

test('speed has one unit, and a position of the arm one name', async ({ page, open }) => {
  await open('/drive', 'standing');
  await keepStanding(page);
  await expect(page.getByText('0 of 0.15 m/s')).toBeVisible();
  await expect(page.locator('main')).not.toContainText('mm/s');
  await page.getByRole('button', { name: 'Keyboard shortcuts' }).click();
  const keys = page.locator('.shortcuts');
  await expect(keys).toContainText('Fold');
  await expect(keys).not.toContainText('Carry');
});

/** Every number of degrees Celsius in sight without its color. What a scale or a chart is marked with has it there. */
const bare = (page: Page) =>
  page.evaluate(() => {
    const found: string[] = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const [el, text] = [node.parentElement, node.textContent ?? ''];
      // a number and its C may be two texts beside each other
      if (!el?.checkVisibility() || el.closest('.sr, .temp, .tempscale, .graph') || !/\d ?C\b/.test(el.textContent))
        continue;
      if (/\d ?C\b/.test(text) || [...el.childNodes].every((n) => n.nodeType === Node.TEXT_NODE)) found.push(text);
    }
    return found;
  });
test('every temperature has its color, on every screen and in every explanation', async ({ page, open, server }) => {
  const { robot } = server;
  let seen = 0;
  const look = async (where: string) => {
    expect.soft(await bare(page), where).toEqual([]);
    seen += await page.locator('.temp').filter({ visible: true }).count();
  };
  await open('/', 'warm');
  await expect(page.locator('.msg .temp')).toHaveText('71 C');
  await expect(page.locator('.msg .temp i')).toHaveCSS('background-color', 'rgb(213, 81, 104)');
  const screens = ['/', '/servos', '/servos/gripper', '/logs/active', '/logs/all', '/sensors', '/computer', '/settings/rules', '/settings/check', '/settings/servos', '/drive']; // prettier-ignore
  for (const state of ['warm', 'hot'])
    for (const path of screens) {
      SCENARIOS[state]?.(server);
      await page.goto(server.url + path);
      await expect(page.locator('.msg')).toBeVisible();
      await expect(page.locator('main')).not.toContainText(/Measuring|Asking/);
      await look(`${state} ${path}`);
    }
  // what the servo may have to stand up again
  SCENARIOS['hot']?.(server);
  await page.goto(server.url + '/');
  await page.getByRole('button', { name: 'Details' }).click();
  await expect(page.locator('.panel .temp')).toHaveText(['65 C']);
  await look('the banner');
  await page.goto(server.url + '/');
  for (const value of await page.locator('.parts .val').all()) {
    await value.click();
    await expect(page.getByRole('dialog')).toBeVisible();
    await look(`explanation of ${await value.textContent()}`);
    await page.keyboard.press('Escape');
  }
  await page.getByRole('button', { name: 'Temperatures' }).click();
  await expect(page.locator('.tempscale')).toHaveText([/Stops 70Max 80 C$/, /Stops 55Max 65 C$/]);
  await look('the scale');
  for (const [path, name] of [['/computer', /^Temperature: /]] as const) {
    await page.goto(server.url + path);
    await page.getByRole('button', { name }).click();
    await expect(page.getByRole('dialog').locator('.temp').first()).toBeVisible();
    await look(`explanation on ${path}`);
  }
  expect(seen).toBeGreaterThan(60);
  expect(robot.status).not.toBe('moving');
}); // prettier-ignore
