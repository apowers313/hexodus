import type { Page } from '@playwright/test';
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
  ['/drive', 'standing', 'Keyboard control', keepStanding],
  ['/drive', 'standing', 'Walking forward', all(keepStanding, (page) => holdMouse(page, 'Walk forward'))],
  ['/drive', 'standing', 'Press a key to step', all(keepStanding, click('Step'))],
  ['/drive', 'standing', 'Step 1 of 10', all(keepStanding, click('Step'), click('10'), click('Walk forward'))],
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
  ['/arm', 'wrist', 'Caution', keepStanding],
  ['/arm', 'other', 'Take control'],
  ['/arm', 'stopped', 'Turn off motors...'],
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
  ['/settings/robot', 'lying', 'speed.x'],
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
    if (path === '/' && state === 'standing' && !first) return; // it lies down meanwhile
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

test('a click on a servo in the drawing opens that servo', async ({ page, open, server }) => {
  await open('/legs', 'lying');
  const { legs, joints } = server.robot.info;
  const drawn = page.locator('.bodybox .leg');
  await expect(drawn).toHaveCount(legs.length);
  for (let l = 0; l < legs.length; l++)
    for (let k = 0; k < 3; k++) {
      const box = await drawn.nth(l).locator('.sv circle').nth(k).boundingBox();
      if (!box) throw new Error('no servo');
      await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
      const title = joints.find((j) => j.name === legs[l]?.joints[k])?.title ?? '';
      await expect(page.getByRole('heading', { name: title })).toBeVisible();
      await expect(drawn.nth(l).locator('.sv').nth(k)).toHaveClass(/sel/);
    }
  await page.getByRole('navigation', { name: 'Screens' }).getByText('Home').click();
  const knee = await drawn.first().locator('.sv circle').nth(2).boundingBox();
  if (!knee) throw new Error('no servo');
  await page.mouse.click(knee.x + knee.width / 2, knee.y + knee.height / 2);
  await expect(page.getByRole('heading', { name: 'Left front knee' })).toBeVisible();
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
  const servo = (joint: string) => {
    const [l, k] = robot.info.legs.flatMap((leg, at) => {
      const n = leg.joints.indexOf(joint);
      return n < 0 ? [] : [[at, n] as const];
    })[0] ?? [0, 0];
    return page.locator('.bodybox .leg').nth(l).locator('.sv rect').nth(k);
  };
  const number = page.locator('.heat .deg');
  await expect(number).toHaveCount(24);
  await expect(page.locator('.heat .deg.warning')).toHaveText('81');
  await expect(page.locator('.bodybox .deg.caution')).toHaveText('71');
  await expect(page.locator('.armrow .deg.caution')).toHaveText('56');
  await expect(servo('lf_hip')).toHaveCSS('fill', 'rgb(44, 95, 168)');
  await expect(servo('rr_lower')).toHaveCSS('fill', 'rgb(201, 32, 31)');
  await expect(page.getByRole('button', { name: /^Arm: Base turn 50 C, .*Elbow 56 C/ })).toBeVisible();
  // the choice stays, and a click opens the servo
  await page.getByRole('navigation', { name: 'Screens' }).getByText('Log').click();
  await page.goBack();
  await servo('rr_lower').click({ force: true });
  await expect(page.getByRole('heading', { name: 'Right rear knee' })).toBeVisible();
  await page.goBack();
  // no value is no color
  robot.info.joints.forEach((_, i) => (robot.temperature[i] = null));
  await expect(page.locator('.heat .deg').first()).toHaveText('?');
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
  await expect(page.getByRole('dialog')).toContainText('Normal: 40 to 75 C');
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
    expect(await page.locator('.drive .pane').count()).toBe(parts.includes('camera') ? 1 : 2);
    if (parts.includes('camera')) expect(await width('.pane.aro')).toBeCloseTo(await width('.drive'), 0);
    if (parts.includes('scan')) await expect(page.locator('.pane.aro .body')).toBeVisible();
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
