import type { Page } from '@playwright/test';
import { SCENARIOS } from '../fake/scenarios.ts';
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, holdMouse, keepStanding, test } from './setup.ts';

const click = (name: string) => (page: Page) => page.getByRole('button', { name, exact: true }).click();
const all =
  (...jobs: ((page: Page) => Promise<void>)[]) =>
  async (page: Page) => {
    for (const job of jobs) await job(page);
  };
/** Every screen in every situation: what is on it, and what is done before looking. */
const VIEWS: [path: string, state: string, text: string | RegExp, first?: (page: Page) => Promise<void>][] = [
  ['/', 'lying', 'Hold to stand up'],
  ['/', 'standing', 'Hold to lie down', keepStanding],
  ['/', 'standing', 'Lying down in'],
  ['/', 'warm', 'Left front knee is warm (71 C)', keepStanding],
  ['/', 'hot', 'Left front knee overheated'],
  ['/', 'hot', 'ready at', click('Left front knee overheated Show details')],
  ['/', 'hotAndStopped', 'Clear stop'],
  ['/', 'other', 'Laptop is driving'],
  ['/', 'program', 'gait-test'],
  ['/', 'assistant', 'Assistant is in control until'],
  ['/', 'stopped', 'Clear stop'],
  [
    '/',
    'stoppedElsewhere',
    'Turn off motors...',
    (page) => page.getByRole('button', { name: /Show details$/ }).click(),
  ],
  ['/', 'stoppedAtRobot', 'Stopped at the robot'],
  ['/', 'stoppedLying', 'Clear stop'],
  ['/', 'tilted', 'Support the body and set it on level ground.'],
  ['/', 'levelAgain', 'Clear stop'],
  ['/', 'blocked', 'Stopped: right rear knee is blocked'],
  ['/', 'legFailed', 'Hold to lie down'],
  ['/', 'restarted', 'Clear stop'],
  ['/', 'batteryLow', '10.4 V', keepStanding],
  ['/', 'batteryTooLow', '9.9 V', keepStanding],
  ['/', 'batteryEmpty', '9.5 V'],
  ['/', 'powerOff', 'Servo power'],
  ['/', 'noBoard', "The control board doesn't answer"],
  ['/', 'noBoard', 'Strong'], // network, computer, camera and lidar go on
  ['/lidar', 'noBoard', 'Scan rate'],
  ['/camera', 'noBoard', 'Distance at center'],
  ['/', 'mistake', 'Settings file has an error in line 12.'],
  ['/drive', 'lying', 'Hold to stand up'],
  ['/drive', 'standing', 'Arm and camera', keepStanding],
  ['/drive', 'standing', 'STOP while it moves or another has control', all(keepStanding, click('All keys ?'))],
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
  ['/arm', 'lying', 'Wrist turn'],
  ['/arm', 'standing', 'Straight up', keepStanding],
  ['/arm', 'wrist', 'Servo 22, wrist tilt', keepStanding],
  ['/arm/gripper', 'lying', 'Servo 24, gripper'],
  ['/arm', 'other', 'Take control'],
  ['/arm', 'stopped', 'Turn off arm motors...'],
  ['/legs', 'stopped', "Turn off this leg's motors..."],
  ['/', 'blocked', 'Move the robot free, then clear the stop.'],
  ['/drive', 'standing', 'Nobody is in control.'],
  ['/legs', 'lying', 'Moves between'],
  ['/legs/rm_lower', 'standing', 'Right middle knee', keepStanding],
  ['/legs/lf_lower', 'warm', 'Caution', keepStanding],
  ['/legs/rm_lower', 'legFailed', 'Warning'],
  ['/lidar', 'lying', /0\.4\d m ahead left/],
  ['/lidar', 'lying', '4 m', click('Zoom out')],
  ['/lidar', 'lidarPaused', 'Lidar paused.'],
  ['/lidar', 'noLidar', 'The sensor is not connected.'],
  ['/computer', 'lying', 'Memory'],
  ['/computer', 'lying', 'Safety program', (page) => page.getByText('More, for finding a fault').click()],
  ['/sensors', 'lying', 'Acceleration'],
  ['/sensors', 'noBoard', 'Strong'],
  ['/media', 'lying', 'Nothing saved yet'],
  ['/media', 'media', "The robot's clock was not set then", (page) => page.getByText('Time not set').click()],
  ['/media', 'media', 'Delete 4...', (page) => page.getByLabel('All').check()],
  ['/media', 'media', 'Recording video', click('Record video')],
  ['/camera', 'lying', 'Picture saved on the robot', click('Take picture')],
  ['/camera', 'lying', 'seconds', click('For a time')],
  ['/camera', 'lying', 'End video', click('Record video')],
  ['/faults', 'lying', 'No active faults'],
  ['/faults', 'warm', 'Let it cool before walking.', keepStanding],
  ['/log', 'lying', 'Download logs'],
  ['/log', 'stoppedElsewhere', 'Stopped from Laptop'],
  ['/settings', 'lying', 'No problems found'],
  ['/settings/check', 'mistake', '1 problem found'],
  ['/settings/rules', 'lying', 'Top walking speed'],
  ['/settings/robot', 'lying', 'speed.x', (page) => page.getByText('All settings in').click()],
  ['/settings/rules', 'lying', /-?\d+ to \d+ deg/, (page) => page.getByText('How far each joint moves').click()],
  ['/battery', 'lying', 'This robot has no such page'],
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

test('Legs opens the warmest servo, or the one with a fault, and stays with it', async ({ page, open, server }) => {
  const { robot } = server;
  await open('/legs', 'standing');
  const opened = page.locator('.cell[aria-current]');
  const warmest = Math.max(...robot.temperature.slice(0, 18).map((c) => c ?? 0));
  await expect(opened).toContainText(`${Math.round(warmest)} C`);
  const name = await opened.getAttribute('aria-label');
  robot.heat(name?.startsWith('Right rear hip') ? 'lf_hip' : 'rr_hip', 60);
  await expect(page.getByRole('button', { name: /, 60 C/ })).toBeVisible();
  expect(await opened.getAttribute('aria-label')).toBe(name);
  robot.fail('rm_lower');
  await expect(opened).toHaveAttribute('aria-label', /^Right middle knee/);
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
  await expect(disc(5)).toHaveCSS('fill', 'rgb(44, 95, 168)');
  await expect(disc(21)).toHaveCSS('fill', 'rgb(234, 203, 188)'); // one color is one temperature, whatever the servo may get
  await expect(disc(14)).toHaveCSS('fill', 'rgb(201, 32, 31)');
  await expect(button('Servo 5, left front hip, 20 C')).toBeVisible();
  await expect(button(/^Servo 21, elbow, 56 C/)).toBeVisible();
  // the choice stays, and a click opens the servo
  await page.getByRole('navigation', { name: 'Screens' }).getByText('Log').click();
  await page.goBack();
  await button(/^Servo 14, /).click();
  await expect(page.getByRole('heading', { name: 'Servo 14, right rear knee' })).toBeVisible();
  await page.goBack();
  // no value is no color
  robot.info.joints.forEach((_, i) => (robot.temperature[i] = null));
  await expect(page.locator('.heat .said').first()).toHaveText('?');
  await expect(page.locator('.heat .sv.unknown')).toHaveCount(24);
});
test("the browser's Back goes through the screens", async ({ page, open }) => {
  await open('/', 'standing');
  await keepStanding(page);
  const nav = page.getByRole('navigation', { name: 'Screens' });
  const at = async (name: string) => {
    await expect(nav.locator('[aria-current]')).toHaveText(name);
  };
  const screens = ['Drive', 'Camera', 'Arm', 'Legs', 'Lidar', 'Media', 'Faults', 'Log', 'Settings'];
  for (const name of screens) await nav.getByText(name, { exact: true }).click();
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
  await nav.getByText('Legs', { exact: true }).click();
  for (const k of [0, 4, 8, 12, 17]) await page.locator('.cell').nth(k).click();
  await page.goBack();
  await at('Drive');
  await nav.getByText('Arm', { exact: true }).click();
  for (const k of [0, 2, 5]) await page.locator('.cell').nth(k).click();
  await expect(page).toHaveURL(/\/arm\/gripper$/);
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
test('the meters of the computer: a few for everybody, the rest when asked for', async ({ page, open, server }) => {
  await open('/', 'lying');
  await expect(page.getByRole('navigation', { name: 'Screens' })).toBeVisible();
  expect(server.metersAsked).toBe(0); // measured only while somebody looks
  await open('/computer', 'lying');
  for (const name of [/^Processor: \d+%/, /^Memory: 48%/, /^GPU: \d+%/, /^Temperature: 6\d C/])
    await expect(page.getByRole('button', { name })).toBeVisible();
  await expect(page.getByText('Servo power')).toHaveCount(0);
  await expect(page.getByText('Missed rounds')).toHaveCount(0);
  await page.getByRole('button', { name: /^Temperature/ }).click();
  await expect(page.getByRole('dialog')).toContainText('At 97 C it switches itself off.');
  await expect(page.getByRole('dialog')).toContainText('Normal: 40 C to 75 C');
  await page.getByRole('button', { name: 'Close' }).click();
  await page.getByText('More, for finding a fault').click();
  await expect(page.getByText('Missed rounds')).toBeVisible();
  await expect(page.getByRole('button', { name: /^Right middle knee \(servo \d+\): 12 lost answers/ })).toBeVisible();
  await expect(page.getByRole('button', { name: /^Camera: Nobody looks at it/ })).toBeVisible();
  server.measured = { slowed: true, temperature: 90 };
  await expect(page.getByRole('button', { name: /^Processor: .* Slowed down/ })).toBeVisible();
  await expect(page.getByRole('button', { name: /^Temperature: 90 C. Too hot/ })).toBeVisible();
  await expect.poll(() => page.locator('.meter .trend path').first().getAttribute('d')).toMatch(/^M.*L/);
});

test('the bar shows charge, Wi-Fi and tilt on every screen, and says what each is', async ({ page, open, server }) => {
  const { robot } = server;
  await open('/drive', 'lying');
  const bar = page.locator('.bar');
  await expect(bar.getByRole('button', { name: /^Battery 4\d%$/ })).toBeVisible();
  robot.volts = 12.05;
  await bar.getByRole('button', { name: 'Battery 81%' }).click();
  await expect(page.getByRole('dialog')).toContainText('81%, 12.1 V');
  await expect(page.getByRole('dialog')).toContainText('At 0% the robot must lie down.');
  await page.getByRole('button', { name: 'Close' }).click();
  await bar.getByRole('button', { name: 'Wi-Fi Strong' }).click();
  await expect(page.getByRole('dialog')).toContainText('home-wifi: -54 dBm');
  await page.getByRole('button', { name: 'Close' }).click();
  robot.tilt = [-0.1, 0.2];
  await bar.getByRole('button', { name: 'Tilt 13 deg' }).click();
  await expect(page.getByRole('dialog')).toContainText('11 deg forward, 6 deg left');
  await page.getByRole('button', { name: 'Close' }).click();
  robot.supply = 'off';
  await expect(bar.getByRole('button', { name: /^Battery \d+%$/ })).toHaveCount(0);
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

test('Sensors puts a text on the small display', async ({ page, open, server }) => {
  await open('/sensors', 'lying');
  await expect(page.getByText('0.0, -0.1, 9.8 m/s2').or(page.getByText('0.1, -0.1, 9.8 m/s2'))).toBeVisible();
  await page.getByLabel('Text').fill('Hello');
  await page.getByRole('button', { name: 'Show text' }).click();
  await expect(page.locator('.toast')).toHaveText('The display shows it');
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
    const names = await page.getByRole('navigation', { name: 'Screens' }).getByRole('button').allInnerTexts();
    expect(names).toEqual(['Home', 'Servos', 'Sensors', 'Media', 'Faults', 'Log', 'Settings']);
    await expect(page.locator('.bar')).not.toContainText('V');
    await keepStanding(page);
    expect(await page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
    await page.getByRole('navigation', { name: 'Screens' }).getByText('Servos').click();
    await expect(page.getByRole('button', { name: /^Back right lift/ })).toBeVisible();
    expect(await page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
    await page.goto(new URL('/drive', page.url()).href);
    await expect(page.getByText('This robot does not walk')).toBeVisible();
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
    const stand = page.getByRole('button', { name: 'Hold to stand up' });
    await expect(stand).toBeInViewport({ ratio: 1 });
    await page.getByRole('button', { name: 'Temperatures' }).click();
    await expect(stand).toBeInViewport({ ratio: 1 });
    await expect(page.getByText('Degrees Celsius')).toBeInViewport({ ratio: 1 });
  });
test('Home shows what can be done now under a banner too', async ({ page, open }) => {
  await page.setViewportSize({ width: 1280, height: 600 });
  await open('/', 'standing');
  await expect(page.getByRole('button', { name: 'Keep standing' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Hold to lie down' })).toBeInViewport({ ratio: 1 });
});

test('Arm shows the way to end in a low window too', async ({ page, open }) => {
  await page.setViewportSize({ width: 1366, height: 640 });
  await open('/arm', 'standing');
  await keepStanding(page);
  await expect(page.getByRole('button', { name: 'Hold to lie down' })).toBeInViewport({ ratio: 1 });
});
test('every screen has its own title and one main heading', async ({ page, open, server }) => {
  const { name } = server.robot.info;
  for (const [path, title, heading = title] of [
    ['/', 'Home'],
    ['/drive', 'Drive'],
    ['/camera', 'Camera'],
    ['/arm', 'Arm'],
    ['/legs', 'Legs'],
    ['/lidar', 'Lidar'],
    ['/sensors', 'Sensors'],
    ['/media', 'Media'],
    ['/faults', 'Faults'],
    ['/log', 'Log'],
    ['/computer', 'Computer'],
    ['/settings', 'System check'],
    ['/settings/sounds', 'Sounds'],
  ] as const) {
    await open(path, 'warm');
    await expect(page).toHaveTitle(`${title} - ${name} - ROSpider OS`);
    await expect(page.getByRole('heading', { level: 1 })).toHaveText([heading]);
  }
});

test('Tilt, Battery and Network open the screen that shows them, and the battery tells where its warning is set', async ({
  page,
  open,
}) => {
  await open('/', 'lying');
  for (const name of ['Tilt', 'Battery', 'Network']) {
    await page.locator('.parts').getByRole('button', { name, exact: true }).click();
    await expect(page).toHaveURL(/\/sensors$/);
    await expect(page.getByRole('button', { name: `${name}. What this means.` })).toBeVisible();
    await page.goBack();
  }
  await page.locator('.bar .bt').click();
  await expect(page.getByRole('dialog')).toContainText(
    'It warns below 10%; change that under Settings, Robot settings.',
  );
  await page.getByRole('button', { name: 'Open Sensors' }).click();
  await expect(page).toHaveURL(/\/sensors$/);
});

test('an address that names nothing says so', async ({ page, open }) => {
  await open('/battery', 'lying');
  for (const [path, text] of [
    ['/battery', 'This robot has no such page'],
    ['/settings/nonsense', 'This robot has no such page'],
    ['/legs/nonsense', 'This robot has no such servo'],
  ] as const) {
    await page.goto(new URL(path, page.url()).href);
    await expect(page.getByText(text)).toBeVisible();
  }
  await page.getByRole('main').getByRole('button', { name: 'Home' }).click();
  await expect(page.getByRole('button', { name: 'Hold to stand up' })).toBeVisible();
});

test("the robot's computer has one name, and its place in the navigation", async ({ page, open }) => {
  await open('/sensors', 'lying');
  await page.getByRole('button', { name: 'Open Computer' }).click();
  await expect(page.getByRole('heading', { name: 'Computer', exact: true })).toBeVisible();
  await expect(page.getByText('Jetson Nano')).toBeVisible();
  await expect(page.getByRole('navigation', { name: 'Screens' }).locator('[aria-current]')).toHaveText('Sensors');
});

test('the state and every value of a servo say what they mean', async ({ page, open }) => {
  await open('/legs/lf_hip', 'lying');
  const dialog = page.getByRole('dialog');
  await page.locator('.bar .st').click();
  await expect(dialog).toContainText('The robot lies on its belly, and its joints move freely.');
  await page.getByRole('button', { name: 'Close' }).click();
  for (const [name, text] of [
    ['Temperature', 'does not walk from 70 C on'],
    ['Voltage', 'measured in this servo'],
    ['Commanded', 'None while the motor is off'],
    ['Measured', 'The angle the servo reports'],
    ['Motor', 'Off: the joint moves freely'],
  ] as const) {
    await page
      .locator('.figs')
      .getByRole('button', { name: new RegExp(`^${name}: `) })
      .click();
    await expect(dialog).toContainText(text);
    await page.getByRole('button', { name: 'Close' }).click();
  }
});

test('the menu of a zoomed page shows every entry without a scroll', async ({ page, open }) => {
  await page.setViewportSize({ width: 640, height: 360 });
  await open('/', 'lying');
  await page.getByRole('button', { name: 'Menu' }).click();
  const entries = page.locator('.menulist button');
  await expect(entries).toHaveCount(11);
  for (const entry of await entries.all()) await expect(entry).toBeInViewport({ ratio: 1 });
});

test('speed has one unit, and a position of the arm one name', async ({ page, open }) => {
  await open('/drive', 'standing');
  await keepStanding(page);
  await expect(page.getByText('0 of 0.15 m/s')).toBeVisible();
  await expect(page.locator('main')).not.toContainText('mm/s');
  await page.getByRole('button', { name: 'All keys ?' }).click();
  const keys = page.locator('.board');
  await expect(keys).toContainText('Fold');
  await expect(keys).not.toContainText('Carry');
});

/** Every number of degrees Celsius in sight that stands on no patch of its color. */
const bare = (page: Page) =>
  page.evaluate(() => {
    const found: string[] = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const [el, text] = [node.parentElement, node.textContent ?? ''];
      // a number and its C may be two texts beside each other
      if (!el?.checkVisibility() || el.closest('.sr, .temp, .templabel') || !/\d ?C\b/.test(el.textContent)) continue;
      if (/\d ?C\b/.test(text) || [...el.childNodes].every((n) => n.nodeType === Node.TEXT_NODE)) found.push(text);
    }
    return found;
  });
test('every temperature stands on its color, on every screen and in every explanation', async ({ page, open, server }) => {
  const { robot } = server;
  let seen = 0;
  const look = async (where: string) => {
    expect.soft(await bare(page), where).toEqual([]);
    seen += await page.locator('.temp, .templabel').filter({ visible: true }).count();
  };
  await open('/', 'warm');
  await expect(page.locator('.msg .temp')).toHaveText('71 C');
  await expect(page.locator('.msg .temp')).toHaveCSS('background-color', 'rgb(223, 109, 89)');
  const screens = ['/', '/legs', '/arm', '/faults', '/log', '/sensors', '/computer', '/settings/rules', '/settings/check', '/settings/servos', '/drive']; // prettier-ignore
  for (const state of ['warm', 'hot'])
    for (const path of screens) {
      SCENARIOS[state]?.(server);
      await page.goto(server.url + path);
      await expect(page.locator('.msg')).toBeVisible();
      await expect(page.locator('main')).not.toContainText(/Measuring|Asking/);
      if (path === '/computer') await page.getByText('More, for finding a fault').click();
      await look(`${state} ${path}`);
    }
  // the bar that fills while the servo cools
  SCENARIOS['hot']?.(server);
  await page.goto(server.url + '/');
  await page.getByRole('button', { name: 'Left front knee overheated Show details' }).click();
  await expect(page.locator('.cool .temp')).toHaveText([/8\d C|7\d C/, '65 C']);
  await look('the banner');
  await page.goto(server.url + '/');
  for (const value of await page.locator('.parts .val').all()) {
    await value.click();
    await expect(page.getByRole('dialog')).toBeVisible();
    await look(`explanation of ${await value.textContent()}`);
    await page.keyboard.press('Escape');
  }
  await page.getByRole('button', { name: 'Temperatures' }).click();
  await expect(page.locator('.tempscale .temp')).toHaveText(['20 C', '35 C', '50 C', '65 C', '80 C']);
  await look('the scale');
  for (const [path, name] of [['/legs', /^Temperature: /], ['/computer', /^Temperature: /], ['/computer', /^Temperature by place/]] as const) {
    await page.goto(server.url + path);
    if (String(name).includes('place')) await page.getByText('More, for finding a fault').click();
    await page.getByRole('button', { name }).click();
    await expect(page.getByRole('dialog').locator('.temp').first()).toBeVisible();
    await look(`explanation on ${path}`);
  }
  expect(seen).toBeGreaterThan(100);
  expect(robot.status).not.toBe('moving');
}); // prettier-ignore
