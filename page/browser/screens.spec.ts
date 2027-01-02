import type { Page } from '@playwright/test';
import { SCENARIOS } from '../fake/scenarios.ts';
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, holdMouse, keepStanding, test, posture, goTo, menuOf, pass } from './setup.ts';

const click = (name: string) => (page: Page) => page.getByRole('button', { name, exact: true }).click();
const all =
  (...jobs: ((page: Page) => Promise<void>)[]) =>
  async (page: Page) => {
    for (const job of jobs) await job(page);
  };
const explain = (page: Page) => page.locator('.bar .bt').click();
/** Every screen in every situation: what is on it, and what is done before looking. */
const VIEWS: [path: string, state: string, text: string | RegExp, first?: (page: Page) => Promise<void>][] = [
  ['/', 'lying', 'Take control'],
  ['/', 'lying', 'Motors off', click('Take control')],
  ['/', 'standing', 'Video length', all(keepStanding, click('More'))],
  ['/', 'standing', 'Standing', keepStanding],
  ['/', 'standing', 'Lying down in'],
  ['/', 'warm', 'Left front knee is warm, 71 C', keepStanding],
  ['/', 'hot', 'Left front knee overheated'],
  ['/', 'hot', 'The robot lay down to cool. Ready when the left front knee is at 65 C'],
  ['/', 'hotAndStopped', 'Clear stop'],
  ['/', 'other', 'Laptop is in control.'],
  ['/', 'program', 'gait-test'],
  ['/', 'assistant', 'Assistant is in control until'],
  ['/', 'stopped', 'Clear stop'],
  ['/', 'stoppedElsewhere', 'Turn off motors...', (page) => page.getByRole('button', { name: 'Details' }).click()],
  ['/', 'stoppedAtRobot', 'Stopped at the robot'],
  ['/', 'stoppedLying', 'Clear stop'],
  ['/', 'tilted', 'Support the body and set it on level ground.'],
  ['/', 'levelAgain', 'Clear stop'],
  ['/', 'blocked', 'Stopped: right rear knee is blocked'],
  ['/', 'legFailed', /leg failed/],
  ['/', 'restarted', 'Clear stop'],
  ['/', 'batteryLow', '10.4 V', all(keepStanding, explain)],
  ['/', 'batteryTooLow', '9.9 V', keepStanding],
  ['/', 'batteryEmpty', '9.5 V', explain],
  ['/', 'powerOff', 'Servo power'],
  ['/', 'noBoard', 'Control board not responding'],
  ['/', 'mistake', 'Settings file error, line 12'],
  ['/', 'standing', 'Tilt fwd', all(keepStanding, click('Body'))],
  [
    '/',
    'standing',
    'STOP while the robot moves or someone else is in control',
    all(keepStanding, click('More'), click('Keyboard shortcuts')),
  ],
  ['/', 'aside', /Camera looks \d+ deg left/, keepStanding],
  ['/', 'standing', 'Walking forward', all(keepStanding, (page) => holdMouse(page, 'Walk forward'))],
  ['/', 'standing', 'Step 1 of 10', all(keepStanding, click('10'), click('Walk forward'))],
  ['/', 'videoPaused', 'Video paused.', keepStanding],
  ['/', 'noVideo', 'No video'],
  ['/robot/limb_yaw', 'lying', 'Wrist turn'],
  ['/robot/limb_yaw', 'standing', 'Arm controls', keepStanding],
  ['/robot', 'wrist', 'Warm', keepStanding],
  ['/robot/gripper', 'lying', '0 to 100% open'],
  ['/robot/limb_yaw', 'other', 'Laptop in control'],
  ['/robot/limb_yaw', 'stopped', 'Turn off arm motors...'],
  ['/robot/rm_lower', 'stopped', "Turn off this leg's motors..."],
  ['/', 'blocked', 'Free the robot, then clear the stop.'],
  ['/', 'standing', 'Nobody is in control.'],
  ['/robot', 'lying', 'Over first limit'],
  ['/robot/rm_lower', 'standing', 'Right middle knee', keepStanding],
  ['/robot/lf_lower', 'warm', 'Walking stops', keepStanding],
  ['/robot/lf_lower', 'hot', 'Too hot'],
  ['/robot/rm_lower', 'legFailed', 'Warning'],
  ['/', 'lidarPaused', 'Lidar paused.'],
  ['/', 'noLidar', 'Lidar not connected.'],
  ['/computer', 'lying', 'Memory'],
  ['/computer', 'lying', 'Missed cycles'],
  ['/computer', 'noBoard', 'Jetson Nano'],
  ['/sensors', 'lying', 'Acceleration'],
  ['/sensors', 'noBoard', 'IMU motion'],
  ['/media', 'lying', 'No photos or videos'],
  ['/media', 'media', "Time unknown: the robot's clock", (page) => page.getByText('No date').click()],
  ['/media', 'media', 'Delete 1...', (page) => page.getByRole('checkbox').first().check()],
  ['/media', 'media', 'Taken', click('List')],
  ['/', 'lying', 'Photo saved', click('Take photo')],
  ['/', 'lying', /^0:0/, click('Record video')],
  ['/logs/active', 'lying', 'No active faults'],
  ['/logs/active', 'warm', 'Let it cool before walking.', keepStanding],
  ['/logs/faults', 'hot', 'Warning'],
  ['/logs/all', 'lying', 'Download logs'],
  ['/logs/all', 'noBoard', 'The Wi-Fi was tried: joined.'],
  ['/logs/system', 'noBoard', 'Not checked'],
  ['/logs/all', 'stoppedElsewhere', 'Stopped from Laptop'],
  ['/settings', 'lying', 'Appearance'],
  ['/settings/maintenance', 'lying', 'No problems found'],
  ['/settings/maintenance', 'mistake', '1 problem found'],
  ['/settings/robot', 'mistake', 'Settings file error'],
  ['/settings/robot', 'lying', 'speed.x'],
  ['/settings/safety', 'lying', 'From (deg)'],
  ['/battery', 'lying', 'Page not found'],
  ['/settings/system', 'standing', 'Restart programs', keepStanding],
  ['/settings/system', 'lying', 'Password for "Home"', (page) => page.getByRole('row', { name: 'Home' }).click()],
  ['/settings/security', 'lying', 'Create new key...'],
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
      await pass(150);
      await expect
        .poll(() => page.evaluate(faultsOfLayout, { zoomed: width === 360, signIn: false }), `at ${width} x ${height}`)
        .toEqual([]);
    }
    await page.mouse.up();
  });
});

test('Robot tells of the warmest servo, and none is chosen before somebody does it', async ({ page, open, server }) => {
  const { robot } = server;
  await open('/robot', 'standing');
  await expect(page.locator('.headrow')).toContainText(/Warmest .* \d+ C\s*Over limit 0/);
  robot.heat('rr_hip', 65);
  await expect(page.getByRole('button', { name: /hip, 65 C$/ })).toBeVisible();
  robot.fail('rm_lower');
  await expect(page.getByRole('button', { name: /^Right middle knee/ }).locator('svg')).toBeVisible(); // its sign in the table
  await expect(page.locator('.grid [aria-pressed=true]')).toHaveCount(0);
  await expect(page.locator('.pickline, .detail24')).toHaveCount(0);
  await expect(page.getByText('Select a servo for details')).toBeVisible();
});

test('a second press on the chosen servo, or Esc, chooses none, and Back leaves Robot', async ({ page, open, server }) => {
  await open('/', 'lying');
  await page.getByRole('link', { name: 'Open' }).or(page.getByRole('button', { name: 'Open', exact: true })).click();
  const knee = page.getByRole('button', { name: /^Left front knee/ });
  const none = async () => {
    await expect(page).toHaveURL(/\/robot$/);
    await expect(knee).toHaveAttribute('aria-pressed', 'false');
    await expect(page.locator('.detail24')).toHaveCount(0);
  };
  for (const end of [() => knee.click(), () => page.keyboard.press('Escape')]) {
    await knee.click();
    await expect(page).toHaveURL(/\/robot\/lf_lower$/);
    await expect(page.getByRole('heading', { name: 'Left front knee' })).toBeVisible();
    await end();
    await none();
  }
  expect(server.robot.status).not.toBe('stopped');
  await knee.click();
  await page.goBack();
  await expect(page).toHaveURL(/:\d+\/$/);
}); // prettier-ignore

test('in control Esc is STOP, and the chosen servo stays', async ({ page, open, server }) => {
  await open('/robot/lf_lower', 'standing');
  await keepStanding(page);
  await page.keyboard.press('Escape');
  await expect.poll(() => server.robot.status).toBe('stopped');
  await expect(page).toHaveURL(/\/robot\/lf_lower$/);
}); // prettier-ignore

test("the browser's Back goes through the screens", async ({ page, open }) => {
  await open('/', 'standing');
  await keepStanding(page);
  const at = (name: string) => expect(page).toHaveTitle(new RegExp(`^${name} - `));
  const screens = ['Robot', 'Media', 'Sensors', 'Logs', 'Settings'];
  for (const name of screens) await goTo(page, name);
  await page.getByRole('tab', { name: 'Safety' }).click();
  await page.goBack();
  await expect(page.getByRole('tab', { name: 'This device', selected: true })).toBeVisible();
  for (const name of [...screens.slice(0, -1).reverse(), 'Home']) {
    await page.goBack();
    await at(name);
  }
  await page.goForward();
  await at('Robot');
  // looking at one servo after the other is no step
  for (const k of [0, 8, 17, 18, 23]) await page.locator('.grid td button').nth(k).click();
  await expect(page).toHaveURL(/\/robot\/gripper$/);
  await page.goBack();
  await at('Home');
  // what is open closes, and what moves is let go
  await page.locator('.bar .bt').click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.goForward();
  await at('Robot');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await page.goBack();
  await page.keyboard.down('w');
  await expect(page.locator('.bar')).toContainText('Walking forward');
  await page.goForward();
  await at('Robot');
  await expect(page.locator('.bar')).not.toContainText('Walking forward');
  await page.keyboard.up('w');
  await page.reload();
  await at('Robot');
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
  await expect(row('Sensor data', 'Camera')).toHaveText('Camera-Not in use0');
  await expect(row('Sensor data', 'IMU')).toHaveText('IMU113.6Now0');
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
  await expect(page).toHaveURL(/\/robot$/);
});
for (const width of [390, 844, 1000, 1366, 1440, 1920])
  test(`Sensors and Computer stand on one line with their cards, ${width} wide`, async ({ page, open }) => {
    await page.setViewportSize({ width, height: 900 });
    await open('/sensors', 'lying');
    await expect(page.locator('.meter')).toHaveCount(4);
    const { titles, cards, names, heads, columns } = await page.evaluate(() => {
      const all = (what: string) => [...document.querySelectorAll(what)];
      const box = (e: Element | undefined) => e?.getBoundingClientRect() ?? new DOMRect();
      const middle = (e: Element) => box(e).top + box(e).height / 2;
      const look = (e: Element) => {
        const { padding, fontSize, fontWeight, color, borderBottom } = getComputedStyle(e);
        return [Math.round(box(e).height), padding, fontSize, fontWeight, color, borderBottom].join();
      };
      return {
        titles: all('.sensors h1, #computer-title').map(middle),
        cards: ['.own .box', '.meter'].map((what) => box(all(what)[0]).top),
        names: ['.own .box > h2', '.meter > span'].map((what) => middle(all(what)[0] ?? document.body)),
        heads: new Set(all('.sensors .box > :is(h2, h3)').map(look)).size,
        columns: new Set(all('.sensors .box:not(.meter)').map((e) => box(e).left)).size,
      };
    });
    const [[title = 0, other = 0], [card = 0, meter = 0]] = [titles, cards];
    expect(heads).toBe(1);
    if (width >= 1000) {
      expect(other).toBeCloseTo(title, 0);
      expect(meter).toBeCloseTo(card, 0);
      expect(Math.abs((names[1] ?? 0) - (names[0] ?? 0))).toBeLessThanOrEqual(1);
    } else expect(other).toBeGreaterThan(card);
    if (width < 500) expect(columns).toBe(1);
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
  await open('/', 'lying');
  const bar = page.locator('.bar');
  const dialog = page.getByRole('dialog');
  const close = () => page.getByRole('button', { name: 'Close', exact: true }).click();
  await expect(bar.getByRole('button', { name: /^Battery 4\d%$/ })).toBeVisible();
  robot.volts = 12.05;
  await bar.getByRole('button', { name: 'Battery 81%' }).click();
  await expect(dialog).toContainText('81%, 12.1 V');
  await expect(dialog).toContainText('Walking stops');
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
  await expect(dialog).toContainText(/WarmestElbow.*Walking stops.*55 C.*Max.*65 C/);
  await page.getByRole('button', { name: 'Open Robot' }).click();
  await expect(page).toHaveURL(/\/robot\/limb_elbow$/);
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

test("Logs has what the robot's programs wrote, also while the control board is silent", async ({
  page,
  open,
  server,
}) => {
  await open('/logs', 'noBoard');
  const chosen = page.getByRole('region', { name: 'Chosen entry' });
  await expect(chosen).toContainText('That is normal while its power switch is off');
  await expect(chosen).toContainText('Lidar, camera and logs work without the control board.');
  const part = page.getByRole('combobox', { name: 'Part' });
  const entries = page.locator('.entry');
  expect(server.logAsked).toBe(0); // the active faults need none of it
  await part.selectOption('Camera');
  await expect(page).toHaveURL(/\/logs\/camera$/);
  await expect(entries).toHaveText([/^[\d:]{8}CameraRobotrospider-camera .*waiting for readers$/]);
  await part.selectOption('System');
  await expect(entries.filter({ hasText: 'Lidar: 0.1 s old.' })).toHaveText(/OK$/);
  await expect(entries.filter({ hasText: 'Battery: Unknown while' })).toHaveText(/Not checked$/);
  await pass(2000);
  await page.reload(); // what the page itself saw is gone; the robot still knows its stops
  await part.selectOption('All');
  await expect(entries.filter({ hasText: 'Control board stopped responding' })).toHaveCount(1);
  await expect(entries.filter({ hasText: 'waiting for readers' })).toHaveCount(1);
  const last = page.getByText('Faults and movements: since');
  await last.scrollIntoViewIfNeeded();
  const [line, main] = [await last.boundingBox(), await page.getByRole('main').boundingBox()];
  expect(line?.y).toBeGreaterThan(main?.y ?? 0); // under the list, not behind the bar
  const times = await entries.locator('time').allTextContents();
  expect(times).toEqual([...times].sort().reverse());
});
test('Logs asks for what is new only while it shows it, and brings what is older when asked', async ({
  page,
  open,
  server,
}) => {
  const line = (n: number) => ({
    time: `2026-01-01T00:00:${String(n).padStart(2, '0')}.000000Z`,
    part: 'lidar' as const,
    text: `line ${n}`,
  });
  server.log = Array.from({ length: 50 }, (_, i) => line(50 - i)).flatMap((l) => Array.from({ length: 5 }, () => l));
  await open('/logs/lidar', 'lying');
  const entries = page.locator('.entry');
  await expect(entries).toHaveCount(200);
  await expect(entries.first()).toContainText('line 50');
  await page.getByRole('button', { name: 'Show older' }).click();
  await expect(entries).toHaveCount(250);
  await expect(entries.last()).toContainText('line 1');
  await expect(page.getByRole('button', { name: 'Show older' })).toHaveCount(0);
  const asked = server.logAsked;
  await pass(31_000);
  await expect(entries).toHaveCount(250); // what somebody reads stays
  expect(server.logAsked).toBe(asked);
  await page.getByRole('combobox', { name: 'Part' }).selectOption('All');
  await expect.poll(() => server.logAsked).toBe(asked + 1);
  await pass(31_000);
  await expect.poll(() => server.logAsked).toBe(asked + 2);
  await goTo(page, 'Sensors');
  await pass(31_000);
  expect(server.logAsked).toBe(asked + 2);
});
test('Logs says why it cannot show lines of an older system, and shows the rest', async ({ page, open, server }) => {
  server.logFails = "This robot's system software is too old to show log lines here. Download the logs instead.";
  await open('/logs/all', 'noBoard');
  await pass(2000);
  await page.reload();
  await expect(page.getByRole('status').filter({ hasText: 'too old to show log lines' })).toBeVisible();
  await expect(page.locator('.entry').filter({ hasText: 'Control board stopped responding' })).toHaveCount(1);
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
  await chosen.getByRole('button', { name: 'View servo' }).click();
  await expect(page).toHaveURL(/\/robot\/lf_lower$/);
});

test('over a weak Wi-Fi the questions about the computer do not pile up', async ({ page, open, server }) => {
  let [asked, most] = [0, 0];
  page.on('request', (r) => (asked += Number(r.url().endsWith('/computer'))));
  server.late['/api/v1/computer'] = 3000;
  await open('/sensors', 'lying');
  const count = () => {
    most = Math.max(most, server.waiting.size);
    return asked;
  };
  await expect.poll(count).toBeGreaterThan(2);
  expect(most).toBe(1);
});

test('Robot settings puts a text on the small display', async ({ page, open, server }) => {
  await open('/settings/robot', 'lying');
  await page.getByLabel('Display text').fill('Hello');
  await page.getByRole('button', { name: 'Send' }).click();
  await expect(page.locator('.toast')).toHaveText('Sent to the display');
  expect(server.displayed).toEqual(['Hello']);
});

test('dark, light and more contrast all keep text readable', async ({ page, open }) => {
  await open('/settings/device', 'lying');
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
  await page.getByRole('switch', { name: 'Increase contrast' }).click();
  await expect(page.getByRole('switch', { name: 'Increase contrast' })).toBeChecked();
});

test.describe('a robot with eight servos and nothing else', () => {
  test.use({ folder: '../../tests/robots/small/' });
  test('shows what it has and no more', async ({ page, open }) => {
    await open('/', 'standing');
    const names = await (await menuOf(page)).getByRole('button').allInnerTexts();
    expect(names).toEqual(['Home', 'Robot', 'Sensors', 'Logs', expect.stringMatching(/^Settings/), 'Shut down...']);
    await expect(page.locator('.bar .bt')).toHaveCount(0);
    await keepStanding(page);
    await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
    await goTo(page, 'Robot');
    await expect(page.getByRole('button', { name: /^Back right lift/ })).toBeVisible();
    await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
    await page.goto(new URL('/drive', page.url()).href);
    await expect(page).toHaveURL(/\/$/); // an old address
  });
});
for (const parts of [['camera'], ['scan'], ['scan', 'camera']])
  test(`Home without ${parts.join(' and ')} leaves no hole`, async ({ page, open, server }) => {
    const { info } = server.robot;
    info.sensors = info.sensors.filter((s) => !parts.includes(s.name));
    await open('/', 'standing');
    await keepStanding(page);
    await expect(page.getByRole('region', { name: 'Robot model' })).toBeVisible();
    await expect(page.getByRole('region', { name: 'Lidar map' })).toHaveCount(parts.includes('scan') ? 0 : 1);
    await expect(page.getByRole('button', { name: 'Take photo' })).toHaveCount(parts.includes('camera') ? 0 : 1);
    await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
  });

test('shows on a picture where the Stop button of the robot is', async ({ page, open, server }) => {
  await open('/settings/safety', 'lying');
  const { outline, places } = server.robot.info;
  expect(places?.stop_button).toBeDefined();
  const body = await page.locator('.where [data-path=outline]').boundingBox();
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
    ['/robot', 'Robot'],
    ['/sensors', 'Sensors'],
    ['/media', 'Media'],
    ['/logs', 'Logs'],
    ['/computer', 'Sensors'],
    ['/settings', 'Settings'],
    ['/settings/safety', 'Safety', 'Settings'],
  ] as const) {
    await open(path, 'warm');
    await expect(page).toHaveTitle(`${title} - ${name} - Hexodus`);
    await expect(page.getByRole('heading', { level: 1 })).toHaveText([heading]);
  }
});

test('the explanation of a value in the strip opens the screen that shows it', async ({ page, open }) => {
  await open('/', 'lying');
  await page.locator('.bar .bt').click();
  await expect(page.getByRole('dialog')).toContainText('Warning level10%');
  await page.getByRole('button', { name: 'Open Sensors' }).click();
  await expect(page).toHaveURL(/\/sensors$/);
});

test('an address that names nothing says so', async ({ page, open }) => {
  await open('/battery', 'lying');
  for (const [path, text] of [
    ['/battery', 'Page not found'],
    ['/settings/nonsense', 'Page not found'],
    ['/logs/nonsense', 'Page not found'],
    ['/robot/nonsense', 'Servo not found'],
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
    ['/legs', '/robot', 'Left front'],
    ['/legs/lf_hip', '/robot/lf_hip', 'Walking stops'],
    ['/arm', '/robot/limb_yaw', 'Base turn'],
    ['/limb/gripper', '/robot/gripper', '0 to 100% open'],
    ['/faults', '/logs/active', 'No active faults'],
    ['/log', '/logs/all', 'Download logs'],
    ['/servos', '/robot', 'Left front'],
    ['/servos/lf_hip', '/robot/lf_hip', 'Walking stops'],
    ['/lidar', '/', 'Take control'],
    ['/camera', '/', 'Take control'],
    ['/settings/update', '/settings/system', 'Check for updates'],
    ['/settings/stop', '/settings/safety', 'About STOP'],
    ['/settings/key', '/settings/security', 'Application keys'],
  ] as const) {
    await page.goto(server.url + from);
    await expect(page.getByRole('main').getByText(says).filter({ visible: true }).first()).toBeVisible();
    await expect(page).toHaveURL(server.url + to);
  }
});
test('Media stands at the top level of the menu, and no screen Camera or Lidar is left', async ({ page, open }) => {
  await open('/media', 'media');
  const entries = page.getByRole('navigation', { name: 'Screens' }).getByRole('button');
  await expect(entries).toHaveText(['Home', 'Robot', 'Media', 'Sensors', 'Logs', /^Settings/, 'Shut down...']); // where an update is there, it says so
  const left = await entries.locator('span').evaluateAll((all) => all.map((e) => e.getBoundingClientRect().left));
  expect(new Set(left).size).toBe(1);
  await expect(page.getByRole('tab')).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Media' })).toBeVisible();
  await expect(page.getByText(/^Storage .* free$/)).toBeVisible();
});

test('the state says what it means', async ({ page, open }) => {
  await open('/robot', 'lying');
  const dialog = page.getByRole('dialog');
  await page.locator('.bar .st strong').click();
  await expect(dialog).toContainText('The robot is lying down. Its joints move freely.');
  await page.getByRole('button', { name: 'Close' }).click();
});

test('the menu stands beside the screen where there is room, and stays as it was left', async ({ page, open }) => {
  await open('/robot', 'lying');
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
  [844, 390, '/robot'],
  [390, 844, '/robot'],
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
      await expect(menu.getByRole('button')).toHaveCount(7);
      for (const entry of await menu.getByRole('button').all()) await expect(entry).toBeInViewport({ ratio: 1 });
      const [line, list] = [await page.locator('.msg').boundingBox(), await menu.boundingBox()];
      expect(list?.y).toBeCloseTo((line?.y ?? 0) + (line?.height ?? 0), 0);
      await close();
      await expect(menu).toHaveCount(0);
    }
    expect(server.robot.status).toBe('stopped');
  });
test('the menu marks the screen of a part with a fault, and counts the faults at Logs', async ({ page, open }) => {
  await open('/sensors', 'hot');
  const menu = page.getByRole('navigation', { name: 'Screens' });
  await expect(menu.getByRole('button', { name: 'Robot' }).locator('.s-warning')).toBeVisible();
  await expect(menu.getByRole('button', { name: 'Home' }).locator('.sign')).toHaveCount(0);
  await expect(menu.getByRole('button', { name: 'Logs 1 active' })).toBeVisible();
  await expect(menu.getByRole('button', { name: 'Settings Update available' })).toBeVisible();
});

test('speed has one unit, and a position of the arm one name', async ({ page, open }) => {
  await open('/', 'standing');
  await keepStanding(page);
  await page.getByRole('button', { name: 'More' }).click();
  await expect(page.getByText('0.0 of 7.5 cm/s')).toBeVisible();
  await expect(page.locator('main')).not.toContainText(/\bm{1,2}\/s/);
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
  const screens = ['/', '/robot', '/robot/gripper', '/logs/active', '/logs/all', '/sensors', '/computer', '/settings/safety', '/settings/maintenance']; // prettier-ignore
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
  await expect(page.locator('.next .temp')).toHaveText(['65 C']);
  await page.getByRole('button', { name: 'Details' }).click();
  await expect(page.locator('.panel .temp')).toHaveText(['65 C']);
  await look('the banner');
  await page.goto(server.url + '/');
  for (const value of await page.locator('.bar .item:not(.menu, .fl)').all()) {
    await value.click();
    await expect(page.getByRole('dialog')).toBeVisible();
    await look(`explanation of ${await value.textContent()}`);
    await page.keyboard.press('Escape');
  }
  await page.goto(server.url + '/robot');
  await expect(page.locator('.tempscale')).toHaveText([/Walking stops 70Max 80 C$/, /Walking stops 55Max 65 C$/]);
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
