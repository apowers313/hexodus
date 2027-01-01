// Every control follows its own finger. Only Chromium lets a test put two fingers on the glass at once.
import type { Locator, Page } from '@playwright/test';
import { Block } from '../fake/block.ts';
import type { FakeServer } from '../fake/server.ts';
import { poseNow } from '../src/robot/moves.ts';
import { expect, hide, keepStanding, middle, test, clearable } from './setup.ts';

type Point = [x: number, y: number];
/** Fingers by their numbers, as the browser itself gets them from the glass. */
async function glass(page: Page) {
  const cdp = await page.context().newCDPSession(page);
  const on = new Map<number, Point>();
  const send = (type: 'touchStart' | 'touchMove' | 'touchEnd' | 'touchCancel', points: Iterable<[number, Point]>) =>
    cdp.send('Input.dispatchTouchEvent', { type, touchPoints: [...points].map(([id, [x, y]]) => ({ id, x, y })) });
  const lift = async (id: number) => {
    const at = on.get(id);
    on.delete(id);
    if (at) await send('touchEnd', on.size ? [[id, at]] : []); // the finger that goes; an empty list lifts them all
  };
  const down = async (id: number, at: Point) => {
    on.set(id, at);
    await send('touchStart', on);
  };
  return {
    down,
    lift,
    move: async (id: number, at: Point) => {
      on.set(id, at);
      await send('touchMove', on);
    },
    tap: async (id: number, at: Point) => {
      await down(id, at);
      await lift(id);
    },
    /** the browser takes them all, as for a gesture of its own */
    cancel: async () => {
      on.clear();
      await send('touchCancel', []);
    },
  };
}
interface Wish {
  velocity?: number[];
  pose?: unknown;
  joints?: unknown;
}
/** Every wish that reaches the robot from now on. */
function listen({ robot }: FakeServer): Wish[] {
  const wishes: Wish[] = [];
  const answer = robot.answer.bind(robot);
  robot.answer = (client, message) => {
    if (message.t === 'wish') wishes.push(message);
    return answer(client, message);
  };
  return wishes;
}
const walks = (w: Wish | undefined) => !!w?.velocity?.some(Boolean);
const moves = (w: Wish | undefined) => walks(w) || !!w?.pose || !!w?.joints;
const pressed = (page: Page, name: string) =>
  expect(page.getByRole('button', { name, exact: true })).toHaveClass(/pressed/);
const nothingPressed = (page: Page) => expect(page.locator('.pressed, .going')).toHaveCount(0);

test.use({ hasTouch: true });

test('one finger: a tap acts once, in every browser', async ({ page, open }) => {
  await open('/', 'standing');
  await keepStanding(page);
  await page.evaluate(() => {
    const seen: string[] = [];
    addEventListener('click', (e) => seen.push(`${(e.target as Element).closest('button')?.textContent}`), true);
    Object.assign(globalThis, { seen });
  });
  await page.getByRole('button', { name: 'Fast', exact: true }).tap();
  await expect(page.getByRole('button', { name: 'Fast', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await page.getByRole('button', { name: 'Joysticks', exact: true }).tap();
  await expect(page.getByRole('button', { name: 'Joysticks', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await page.getByRole('button', { name: 'Keyboard shortcuts' }).tap();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.getByRole('button', { name: 'Close', exact: true }).last().tap();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(await page.evaluate(() => (globalThis as unknown as { seen: string[] }).seen.length)).toBe(4);
});

test.describe('two fingers', () => {
  test.skip(({ browserName }) => browserName !== 'chromium', 'the test tool gives the other browsers one finger only');
  let wishes: Wish[] = [];
  test.beforeEach(async ({ page, open, server }) => {
    await open('/', 'standing');
    await keepStanding(page);
    await expect(page.locator('.cam img')).toBeVisible(); // without a picture a press is one step
    wishes = listen(server);
  });
  const ends = async (page: Page, server: FakeServer) => {
    await nothingPressed(page);
    await expect.poll(() => server.robot.status).not.toMatch(/moving|settling/);
    const count = wishes.length;
    await page.waitForTimeout(400);
    expect(wishes.slice(count).filter(moves)).toEqual([]);
  };

  test('hold two controls; lifting one leaves the other', async ({ page, server }) => {
    const finger = await glass(page);
    await finger.down(1, await middle(page, 'Walk forward'));
    await finger.down(2, await middle(page, 'Turn arm left'));
    await expect.poll(() => wishes.some((w) => walks(w) && w.joints)).toBe(true);
    await finger.lift(1);
    await expect.poll(() => walks(wishes.at(-1))).toBe(false);
    await pressed(page, 'Turn arm left');
    expect(wishes.at(-1)?.joints).toBeDefined();
    await finger.lift(2);
    await ends(page, server);
  });

  test('one walks while the other taps speed and gripper; a stored position waits', async ({ page, server }) => {
    const finger = await glass(page);
    const { robot } = server;
    const grip = () => robot.measured[robot.index('gripper')] ?? 0;
    const at = grip();
    await finger.down(1, await middle(page, 'Walk forward'));
    await expect.poll(() => walks(wishes.at(-1))).toBe(true);
    await finger.tap(2, await middle(page, 'Fast'));
    await expect(page.getByText('Fast from the next push')).toBeVisible();
    await page.waitForTimeout(300);
    expect(wishes.at(-1)?.velocity?.[0]).toBeCloseTo((robot.info.max_speed?.[0] ?? 0) / 2, 9);
    await finger.lift(1);
    await finger.down(1, await middle(page, 'Walk forward'));
    await expect.poll(() => wishes.at(-1)?.velocity?.[0]).toBe(robot.info.max_speed?.[0]);
    await finger.tap(2, await middle(page, 'Open gripper'));
    await expect.poll(grip).toBeGreaterThan(at + 0.1);
    await finger.tap(2, await middle(page, 'Straight up'));
    await expect(page.locator('.toast')).toHaveText('Release the walk and body controls first');
    await expect(page.locator('[data-go="go-straight_up"]')).not.toHaveClass(/going/);
    await pressed(page, 'Walk forward');
    await finger.lift(1);
    await ends(page, server);
  });

  test('STOP and Clear stop work beside a finger that never lifts, and Clear stop moves nothing', async ({
    page,
    server,
  }) => {
    const finger = await glass(page);
    const forward = await middle(page, 'Walk forward');
    await finger.down(1, forward);
    await expect.poll(() => walks(wishes.at(-1))).toBe(true);
    await finger.tap(2, await middle(page, 'Stop'));
    await expect.poll(() => server.robot.status).toBe('stopped');
    await clearable(page);
    wishes.length = 0;
    await finger.tap(2, await middle(page, 'Clear stop'));
    await expect.poll(() => server.robot.status).toBe('ready');
    await expect(page.getByRole('button', { name: 'Walk forward' })).toBeVisible();
    await finger.move(1, [forward[0] + 3, forward[1]]);
    await ends(page, server);
    expect(wishes.filter(moves)).toEqual([]);
    await finger.lift(1);
    await ends(page, server);
    await finger.down(1, await middle(page, 'Walk forward'));
    await expect.poll(() => walks(wishes.at(-1))).toBe(true);
    await finger.lift(1);
    await ends(page, server);
  });

  test('STOP works while another finger scrolls', async ({ page, server }) => {
    await page.setViewportSize({ width: 844, height: 390 });
    await page.goto(`${server.url}/legs`); // Home has nothing to scroll
    const main = page.locator('main');
    await expect(main.getByRole('heading', { level: 1 })).toBeAttached();
    // a place that is no control, so that the finger scrolls
    const at = await page.evaluate(() => {
      for (let y = innerHeight - 10; y > 100; y -= 10)
        for (let x = 10; x < innerWidth; x += 10) {
          const el = document.elementFromPoint(x, y);
          if (el?.closest('main') && !el.closest('button, svg, .steer, .stage')) return [x, y] as [number, number];
        }
      throw new Error('no place');
    });
    const finger = await glass(page);
    await finger.down(1, at);
    for (let i = 1; i <= 8; i++) await finger.move(1, [at[0], at[1] - 10 * i]);
    await expect.poll(() => main.evaluate((el) => el.scrollTop)).toBeGreaterThan(0);
    await finger.down(2, await middle(page, 'Stop'));
    await expect.poll(() => server.robot.status).toBe('stopped');
  });

  const lost: [string, (page: Page, finger: Awaited<ReturnType<typeof glass>>) => Promise<unknown>][] = [
    ['the browser takes the touch', (_, finger) => finger.cancel()],
    ['the tab is hidden', (page) => hide(page)],
    ['the window is lost', (page) => page.evaluate(() => dispatchEvent(new Event('blur')))],
    [
      'an explanation covers the screen',
      async (page, finger) => {
        await finger.tap(3, await middle(page, 'Keyboard shortcuts'));
        await expect(page.getByRole('dialog')).toBeVisible();
      },
    ],
  ];
  for (const [what, happens] of lost)
    test(`both end at once when ${what}`, async ({ page, server }) => {
      const finger = await glass(page);
      await finger.down(1, await middle(page, 'Walk forward'));
      await finger.down(2, await middle(page, 'Turn arm left'));
      await expect.poll(() => wishes.some((w) => walks(w) && w.joints)).toBe(true);
      await happens(page, finger);
      await ends(page, server);
    });

  test('a finger that rests on a button goes on walking, for longer than the menu of a long press takes', async ({
    page,
    server,
  }) => {
    const finger = await glass(page);
    const from = server.robot.stand.y;
    await finger.down(1, await middle(page, 'Walk forward'));
    await page.waitForTimeout(1500);
    await page.evaluate(() => document.querySelector('[data-act="walk-forward"]')?.dispatchEvent(new PointerEvent('contextmenu', { bubbles: true, cancelable: true }))); // prettier-ignore
    await expect.poll(() => server.robot.stand.y - from).toBeGreaterThan(0.2);
    await pressed(page, 'Walk forward');
    await finger.lift(1);
    await ends(page, server);
  });

  test('walking by dragging follows the finger that began, and not through a stop', async ({ page, server }) => {
    const finger = await glass(page);
    const box = await page.locator('.lidarmap').boundingBox();
    if (!box) throw new Error('no lidar picture');
    const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
    await finger.down(1, [x, y]);
    await finger.move(1, [x, y - 60]);
    await expect.poll(() => walks(wishes.at(-1))).toBe(true);
    const ahead = wishes.at(-1)?.velocity;
    await finger.down(2, [x - 60, y + 40]);
    await finger.move(2, [x - 90, y + 40]);
    await finger.lift(2);
    const count = wishes.length;
    await expect.poll(() => wishes.length).toBeGreaterThan(count + 3);
    expect(wishes.at(-1)?.velocity).toEqual(ahead);
    await finger.tap(2, await middle(page, 'Stop'));
    await expect.poll(() => server.robot.status).toBe('stopped');
    await clearable(page);
    await finger.tap(2, await middle(page, 'Clear stop'));
    await expect.poll(() => server.robot.status).toBe('ready');
    await expect(page.locator('.dash.waits')).toHaveCount(0);
    wishes.length = 0;
    for (const d of [30, 60, 90]) await finger.move(1, [x + d, y - d]);
    await ends(page, server);
    expect(wishes.filter(moves)).toEqual([]);
  });

  test('two fingers do not enlarge the page', async ({ page }) => {
    const finger = await glass(page);
    await finger.down(1, [600, 90]);
    await finger.down(2, [700, 90]);
    for (let i = 1; i <= 10; i++) {
      await finger.move(1, [600 - 20 * i, 90]);
      await finger.move(2, [700 + 20 * i, 90]);
    }
    expect(await page.evaluate(() => visualViewport?.scale)).toBe(1);
  });

  test('nothing lies under the notch, the clock or the home bar of a phone', async ({ page }) => {
    const cdp = await page.context().newCDPSession(page);
    for (const [width, height, insets] of [
      [390, 844, { top: 47, right: 0, bottom: 34, left: 0 }],
      [844, 390, { top: 0, right: 47, bottom: 21, left: 47 }],
    ] as const) {
      await page.setViewportSize({ width, height });
      await cdp.send('Emulation.setSafeAreaInsetsOverride', { insets });
      const box = await page.locator('#stop').boundingBox();
      expect(box).toMatchObject({ y: insets.top, x: width - insets.right - (width < 480 ? 84 : 112) });
      const inside = await page.locator('.robot').boundingBox();
      expect(inside).toEqual({
        x: insets.left, y: insets.top, width: width - insets.left - insets.right, height: height - insets.top - insets.bottom,
      }); // prettier-ignore
      for (const opens of ['.bar .menu', '.bar .sg']) {
        await page.locator(opens).tap();
        const pop = await page.locator('#pop').boundingBox();
        if (!pop) throw new Error('nothing opened');
        expect(pop.x).toBeGreaterThanOrEqual(insets.left);
        expect(pop.y).toBeGreaterThanOrEqual(insets.top + 48);
        expect(pop.x + pop.width).toBeLessThanOrEqual(width - insets.right);
        expect(pop.y + pop.height).toBeLessThanOrEqual(height - insets.bottom);
        await page.keyboard.press('Escape');
      }
    }
  });
});

// ---------------------------------------------------------------- joysticks
/** What lies over the lines that show where the jaws come down, or over the lower edge of the picture sideways. */
const overJaws = () => {
  const box = (el: Element) => el.getBoundingClientRect();
  const lines = [...document.querySelectorAll('[data-path=jaws]')].map(box);
  if (!lines.length) return ['no lines'];
  const over = [...document.querySelectorAll('.trays > .group, .rows, .stick .ring, .pan, .panchip, .bar, .msg')].filter((el) => {
    const r = box(el);
    return r.width > 0 && lines.some((l) => r.left < l.right && l.left < r.right && r.top < l.bottom && l.top < r.bottom);
  });
  const [cam, rows] = ['.home > .cam', '.rows'].map((s) => document.querySelector(s)?.getBoundingClientRect());
  const end = cam && cam.top + (cam.height + Math.min(cam.height, cam.width / 1.6)) / 2;
  return [...over.map((el) => el.className), ...(end && rows && end > rows.top ? ['the rows lie over the picture'] : [])];
}; // prettier-ignore

type StickName = 'walk' | 'turn' | 'reach' | 'lift';
const FOUR: StickName[] = ['walk', 'turn', 'reach', 'lift'];
const ring = (page: Page, stick: StickName) => page.locator(`[data-stick=${stick}] .ring`);
/** The middle of a joystick at rest. */
async function center(page: Page, stick: StickName): Promise<Point> {
  const box = await ring(page, stick).boundingBox();
  if (!box) throw new Error(`no joystick ${stick}`);
  return [box.x + box.width / 2, box.y + box.height / 2];
}
const heldSticks = (page: Page) => page.locator('.stick.on');
/** Degrees from straight up, to the right. */
const toward = ([x, y]: Point, deg: number, far: number): Point => [
  x + Math.sin((deg * Math.PI) / 180) * far,
  y - Math.cos((deg * Math.PI) / 180) * far,
];
const joysticks = { controls: 'joysticks' } as const;

test('a joystick follows the mouse, faster the farther it is pushed, and a speed chosen meanwhile waits', async ({
  page,
  open,
  server,
}) => {
  await open('/', 'standing', joysticks);
  await keepStanding(page);
  await expect(page.locator('.cam img')).toBeVisible();
  const wishes = listen(server);
  const most = server.robot.info.max_speed?.[0] ?? 0;
  const at = await center(page, 'walk');
  await page.mouse.move(...at);
  await page.mouse.down();
  await expect(heldSticks(page)).toHaveCount(1);
  await page.waitForTimeout(250);
  expect(wishes.filter(moves)).toEqual([]); // a touch alone moves nothing
  await page.mouse.move(...toward(at, 0, 28), { steps: 3 });
  await expect.poll(() => walks(wishes.at(-1))).toBe(true);
  const slow = wishes.at(-1)?.velocity?.[0] ?? 0;
  expect(slow).toBeLessThan(most / 2);
  await page.mouse.move(...toward(at, 0, 90), { steps: 3 });
  await expect.poll(() => wishes.at(-1)?.velocity?.[0]).toBeCloseTo(most / 2, 9); // Slow, pushed all the way
  await page.getByRole('button', { name: 'Fast', exact: true }).evaluate((b: HTMLElement) => b.click());
  await expect(page.getByText('Fast from the next push')).toBeVisible();
  await page.waitForTimeout(200);
  expect(wishes.at(-1)?.velocity?.[0]).toBeCloseTo(most / 2, 9);
  await page.mouse.up();
  await expect(heldSticks(page)).toHaveCount(0);
  await expect.poll(() => walks(wishes.at(-1))).toBe(false);
  await page.mouse.move(...at);
  await page.mouse.down();
  await page.mouse.move(...toward(at, 0, 90), { steps: 3 });
  await expect.poll(() => wishes.at(-1)?.velocity?.[0]).toBeCloseTo(most, 9);
  await page.mouse.up();
  await expect.poll(() => server.robot.status).toBe('ready');
});
test('the knob of the speed can be dragged, and a press that only lands sets nothing', async ({ page, open }) => {
  await open('/', 'standing', joysticks);
  await keepStanding(page);
  const stop = (name: string) => page.getByRole('button', { name, exact: true });
  await page.mouse.move(...(await middle(page, 'Fast')));
  await page.mouse.down();
  await page.waitForTimeout(150);
  await expect(stop('Slow')).toHaveAttribute('aria-pressed', 'true');
  await page.mouse.move(5, 300);
  await page.mouse.up();
  await expect(stop('Slow')).toHaveAttribute('aria-pressed', 'true');
  for (const name of ['Fast', 'Normal']) {
    const knob = await page.locator('.speed .knob').boundingBox();
    if (!knob) throw new Error('no knob');
    await page.mouse.move(knob.x + 7, knob.y + 7);
    await page.mouse.down();
    await page.mouse.move(...(await middle(page, name)), { steps: 4 });
    await page.mouse.up();
    await expect(stop(name)).toHaveAttribute('aria-pressed', 'true');
    await page.waitForTimeout(200); // the knob goes there
  }
});

test.describe('four joysticks', () => {
  test.skip(({ browserName }) => browserName !== 'chromium', 'the test tool gives the other browsers one finger only');
  test.use({ viewport: { width: 844, height: 390 } });
  let wishes: Wish[] = [];
  let finger: Awaited<ReturnType<typeof glass>>;
  test.beforeEach(async ({ page, open, server }) => {
    await open('/', 'standing', joysticks);
    await keepStanding(page);
    await expect(page.locator('.cam img')).toBeVisible();
    wishes = listen(server);
    finger = await glass(page);
  });
  const joint = ({ robot }: FakeServer, name: string) => robot.measured[robot.index(name)] ?? 0;
  const arm = (server: FakeServer) =>
    ['limb_yaw', 'limb_shoulder', 'limb_elbow', 'limb_wrist', 'limb_roll'].map((name) => joint(server, name));
  const still = async (server: FakeServer) => {
    await expect.poll(() => server.robot.status).not.toMatch(/moving|settling/);
  };

  for (const [width, height] of [[844, 390], [390, 844], [390, 664], [360, 640], [1024, 768]] as const)
    test(`at ${width} x ${height} four fingers hold all four at once, and one more presses STOP`, async ({ page, server }) => {
      await page.setViewportSize({ width, height });
      await expect(page.locator('.stick').filter({ visible: true })).toHaveCount(4);
      await page.waitForTimeout(200);
      const boxes = await page.locator('#stop, .stick .reach').evaluateAll((all) =>
        all.map((e) => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom] as [number, number, number, number]; }));
      for (const [i, a] of boxes.entries()) {
        expect(a[0] >= 0 && a[1] >= 0 && a[2] <= width && a[3] <= height, 'inside the window').toBe(true);
        for (const b of boxes.slice(i + 1)) expect(a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3], 'over each other').toBe(false);
      }
      const at = [await center(page, 'walk'), await center(page, 'turn'), await center(page, 'reach'), await center(page, 'lift')] as const;
      const [body, before] = [server.robot.stand.height, arm(server)];
      for (const [i, point] of at.entries()) await finger.down(i + 1, point);
      await expect(heldSticks(page)).toHaveCount(4);
      for (const [i, point] of at.entries()) await finger.move(i + 1, toward(point, 0, i < 2 ? 42 : 26));
      await expect.poll(() => wishes.some((w) => walks(w) && w.pose && w.joints)).toBe(true);
      await expect.poll(() => server.robot.stand.height).toBeGreaterThan(body + 0.002);
      await expect.poll(() => Math.max(...arm(server).map((v, i) => Math.abs(v - (before[i] ?? 0))))).toBeGreaterThan(0.03);
      // a finger stays with the joystick it began in: that of the small left one slides down onto the large one
      await finger.move(3, [at[0][0], at[0][1] + 10]);
      await page.waitForTimeout(150);
      await expect(heldSticks(page)).toHaveCount(4);
      expect(wishes.at(-1)?.velocity?.[0]).toBeGreaterThan(0);
      await finger.lift(3);
      await expect(heldSticks(page)).toHaveCount(3);
      expect(wishes.at(-1)?.velocity?.[0]).toBeGreaterThan(0);
      await finger.tap(5, await middle(page, 'Stop'));
      await expect.poll(() => server.robot.status).toBe('stopped');
      await expect(page.locator('.stick').filter({ visible: true })).toHaveCount(0);
    }); // prettier-ignore

  test('a thumb that lands anywhere on a joystick, or settles there, moves nothing', async ({ page }) => {
    for (const [width, height] of [[844, 390], [667, 375], [390, 844], [1024, 768]] as const) {
      await page.setViewportSize({ width, height });
      await page.waitForTimeout(200);
      for (const stick of FOUR) {
        const box = await ring(page, stick).boundingBox();
        if (!box) throw new Error(stick);
        const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
        const outer = x < width / 2 ? box.x + 10 : box.x + box.width - 10;
        for (const at of [[x, y + 20], [x, box.y + box.height - 10], [outer, y], [x, box.y + 4]] as Point[]) {
          await finger.down(1, at);
          await finger.move(1, [at[0] + 6, at[1] + 7]); // it rolls as it settles
          await expect(page.locator(`[data-stick=${stick}]`)).toHaveClass(/ on/);
          await page.waitForTimeout(120);
          await finger.lift(1);
          await expect(heldSticks(page)).toHaveCount(0);
        }
      }
    }
    expect(wishes.filter(moves)).toEqual([]);
  }); // prettier-ignore

  test('the right joysticks do one of their two things at a time', async ({ page, server }) => {
    const push = async (stick: StickName, deg: number, far: number) => {
      const at = await center(page, stick);
      wishes.length = 0;
      await finger.down(1, at);
      for (let i = 1; i <= 5; i++) await finger.move(1, toward(at, deg, (far * i) / 5));
      await expect.poll(() => wishes.filter(moves).length).toBeGreaterThan(5);
      await finger.lift(1);
      await still(server);
      return wishes.filter(moves);
    };
    for (const deg of [180, 168, 20, 30, 40]) { // down and up, so that it reaches no end
      const sent = await push('turn', deg, 45);
      expect(sent.some(walks), `${deg} deg off straight`).toBe(false);
      expect(sent.some((w) => w.pose), `${deg} deg off straight`).toBe(true);
    }
    const turned = await push('turn', 50, 45);
    expect(turned.every((w) => walks(w) && !w.pose)).toBe(true);
    const [from, before] = [joint(server, 'gripper'), arm(server)];
    await push('lift', 30, 26); // up, and the thumb drifts: the gripper stays as it is
    expect(joint(server, 'gripper')).toBeCloseTo(from, 2);
    expect(arm(server)).not.toEqual(before);
    await push('lift', -60, 26);
    expect(joint(server, 'gripper')).toBeGreaterThan(from + 0.03); // to the left opens, as fast as it is pushed
    const yaw = joint(server, 'limb_yaw');
    expect((await push('reach', -90, 26)).some(walks)).toBe(false);
    expect(joint(server, 'limb_yaw')).toBeGreaterThan(yaw + 0.01); // to the left
  }); // prettier-ignore

  for (const [width, height] of [[844, 390], [390, 844], [1440, 900]] as const)
    test(`at ${width} x ${height} the thumbs take a block from the floor, ahead and to the side`, async ({ page, server }) => {
      await page.setViewportSize({ width, height });
      const sticks = page.locator('.stick').filter({ visible: true });
      await expect(sticks).toHaveCount(4);
      const { robot } = server;
      /** a thumb goes down on a joystick, pushes it, and lets go when that is so */
      const thumb = async (stick: StickName, deg: number, far: number, until: () => boolean, says = '') => {
        const at = await center(page, stick);
        await finger.down(1, at);
        await finger.move(1, toward(at, deg, far));
        await expect.poll(until, { intervals: [20], message: `${stick} ${deg}` }).toBe(true);
        if (says) await expect(page.getByText(says).filter({ visible: true }).first()).toBeVisible();
        await finger.lift(1);
        await expect(heldSticks(page)).toHaveCount(0);
      };
      const tap = async (button: Locator) => {
        const box = await button.boundingBox();
        if (!box) throw new Error('no button');
        await finger.tap(1, [box.x + box.width / 2, box.y + box.height / 2]);
      };
      const reachDown = async () => {
        const button = page.getByRole('button', { name: 'Reach down', exact: true });
        const opener = page.locator('.opener', { hasText: 'Arm' });
        if (width < 1000 && !(await button.isVisible())) {
          await expect(opener).not.toHaveAttribute('aria-disabled');
          await tap(opener);
        }
        await tap(button);
        await expect.poll(() => poseNow(robot.info, robot.state())).toBe('reach_down');
        await expect(page.locator('.going')).toHaveCount(0);
        await expect(page.getByRole('button', { name: 'Close arm' })).toBeHidden(); // its group gave way to the floor
        await expect(page.locator('[data-path=jaws]')).toBeVisible(); // where the jaws will come down
        await expect.poll(() => page.evaluate(overJaws)).toEqual([]); // nothing lies over them: sideways the picture has moved up
        await expect(page.locator('.vnote')).toHaveCount(0); // and no note lies on the thing
      };
      const takes = async () => {
        const low = () => robot.seat('gripper_tip')?.at[2] ?? 0;
        let [was, same] = [9, 0];
        await thumb('lift', 180, 26, () => {
          same = Math.abs(low() - was) < 0.001 ? same + 1 : 0;
          was = low();
          return same > 30 && low() + robot.stand.height < 0.045; // by itself it stops over the floor
        }, 'The hand is at the floor');
        await thumb('lift', 90, 26, () => robot.gripped);
        await thumb('lift', 0, 26, () => (robot.blocks[0]?.place.at[2] ?? 0) > 0.1);
        expect(robot.gripped).toBe(true);
      };
      /** how far the block lies from the point between the jaws, in the robot's directions */
      const off = () => {
        const [x = 0, y = 0] = robot.seat('gripper_tip')?.at ?? [];
        const [to = 0, ahead = 0] = robot.blocks[0]?.place.at ?? [];
        return { ahead: ahead - robot.stand.y - x, left: robot.stand.x - to - y };
      };
      /** the small left joystick brings the jaws over the block, one way after the other, and back if they went too far */
      const over = async () => {
        const next = () => (['left', 'ahead'] as const).find((way) => Math.abs(off()[way]) > 0.004);
        for (let way = next(); way; way = next()) {
          const on = way;
          const from = Math.sign(off()[on]);
          await thumb('reach', on === 'left' ? -90 * from : 90 - 90 * from, 22, () => off()[on] * from < 0.003);
          await still(server);
        }
      };
      robot.blocks = [new Block(0, 0.25)];
      await reachDown();
      await over();
      await takes();
      await finger.tap(1, await middle(page, 'Stop'));
      await expect.poll(() => robot.status).toBe('stopped');
      await clearable(page);
      await finger.tap(1, await middle(page, 'Clear stop'));
      await expect(sticks).toHaveCount(4);
      // 20 cm ahead of the robot and 12 cm to its left: the arm does not get there, the robot steps aside
      const { x, y } = robot.stand;
      robot.blocks = [new Block(x - 0.12, y + 0.2)];
      await reachDown();
      await thumb('walk', -90, 42, () => robot.stand.x < x - 0.105);
      await still(server);
      await over();
      await takes();
    }); // prettier-ignore

  test('where four do not fit the small pair gives way, and the Arm group does its work', async ({ page }) => {
    const moves = page.locator('.group[aria-label=Arm] [data-act]').filter({ visible: true });
    const opener = page.locator('.opener', { hasText: 'Arm' });
    await opener.click();
    await expect(moves).toHaveCount(4); // tilt and wrist
    for (const [width, height] of [[760, 320], [320, 540]] as const) {
      await page.setViewportSize({ width, height });
      await expect(page.locator('.stick').filter({ visible: true })).toHaveCount(2);
      await expect(page.locator('.stick.small')).toHaveCount(0);
      await expect(moves).toHaveCount(10);
    }
  }); // prettier-ignore

  const LOST: [string, (page: Page, server: FakeServer) => Promise<unknown>, (page: Page, server: FakeServer) => Promise<unknown>][] = [
    ['a stop', (page) => page.keyboard.press('Escape'), async (page) => {
      await clearable(page);
      await finger.tap(5, await middle(page, 'Clear stop'));
    }],
    ['a lost connection', async (page, server) => {
      server.dark = true;
      server.cut();
      await expect(page.getByText('Connection lost').first()).toBeVisible();
    }, async (page, server) => {
      server.dark = false;
      await expect(page.getByRole('button', { name: 'Keep standing' })).toBeVisible();
      await page.waitForTimeout(600);
      await finger.tap(5, await middle(page, 'Keep standing'));
    }],
    ['another in control', (_, server) => Promise.resolve(server.robot.answer(server.join('page', 'Laptop'), { v: 1, t: 'take', seen: server.robot.round, from_other: true })), async (page) => {
      await page.waitForTimeout(600);
      await finger.tap(5, await middle(page, 'Take control'));
    }],
  ]; // prettier-ignore
  for (const [what, leave, back] of LOST)
    test(`joysticks that are held through ${what} do nothing until they are pushed anew`, async ({ page, server }) => {
      const [large, small] = [await center(page, 'walk'), await center(page, 'reach')];
      await finger.down(1, large);
      await finger.down(2, small);
      await finger.move(1, toward(large, 0, 40));
      await finger.move(2, toward(small, 0, 24));
      await expect.poll(() => wishes.some((w) => walks(w) && w.joints)).toBe(true);
      await leave(page, server);
      await expect(page.locator('.stick').filter({ visible: true })).toHaveCount(0);
      await back(page, server);
      await expect(page.locator('.stick').filter({ visible: true })).toHaveCount(4, { timeout: 20_000 });
      wishes.length = 0;
      await finger.move(1, toward(large, 0, 44)); // the fingers are still there and still move
      await finger.move(2, toward(small, 0, 26));
      await page.waitForTimeout(300);
      expect(wishes.filter(moves)).toEqual([]);
      await finger.lift(1);
      await finger.lift(2);
      const again = await center(page, 'walk');
      await finger.down(1, again);
      await finger.move(1, toward(again, 0, 40));
      await expect.poll(() => walks(wishes.at(-1))).toBe(true);
      await finger.lift(1);
      await still(server);
    });
  for (const [what, happens] of [
    ['the window loses the focus', (page) => page.evaluate(() => dispatchEvent(new Event('blur')))],
    ['the tab is hidden', (page) => hide(page)],
    ['the phone is turned', (page) => page.setViewportSize({ width: 390, height: 844 })],
    ['the browser takes the touch', () => finger.cancel()],
  ] as [string, (page: Page) => Promise<unknown>][])
    test(`a joystick lets go when ${what}`, async ({ page, server }) => {
      const at = await center(page, 'walk');
      await finger.down(1, at);
      await finger.move(1, toward(at, 0, 40));
      await expect.poll(() => walks(wishes.at(-1))).toBe(true);
      await happens(page);
      await expect(heldSticks(page)).toHaveCount(0);
      await still(server);
    });
  test('a bar of the browser that takes some of the height takes no joystick out of a hand', async ({
    page,
    server,
  }) => {
    const at = await center(page, 'reach');
    const walk = await center(page, 'walk');
    await finger.down(1, walk);
    await finger.down(2, at);
    await finger.move(1, toward(walk, 0, 40));
    await expect.poll(() => walks(wishes.at(-1))).toBe(true);
    await page.setViewportSize({ width: 844, height: 300 }); // four do not fit here
    await page.waitForTimeout(300);
    await expect(heldSticks(page)).toHaveCount(2);
    expect(walks(wishes.at(-1))).toBe(true);
    await finger.lift(1);
    await finger.lift(2);
    await expect(page.locator('.stick').filter({ visible: true })).toHaveCount(2);
    await still(server);
  });
  test('a second finger opens groups and chooses the speed while a joystick is held', async ({ page, server }) => {
    const at = await center(page, 'walk');
    await finger.down(1, at);
    await finger.move(1, toward(at, 0, 40));
    await expect.poll(() => walks(wishes.at(-1))).toBe(true);
    const fast = await middle(page, 'Fast');
    await finger.down(2, fast);
    await page.waitForTimeout(150);
    await expect(page.getByRole('button', { name: 'Fast', exact: true })).toHaveAttribute('aria-pressed', 'false');
    await finger.lift(2);
    await expect(page.getByText('Fast from the next push')).toBeVisible();
    await finger.tap(2, await middle(page, 'Arm'));
    await finger.tap(2, await middle(page, 'Open gripper'));
    await expect.poll(() => joint(server, 'gripper')).toBeGreaterThan(0.6);
    await finger.tap(2, await middle(page, 'Close arm'));
    await expect(page.locator('.group').filter({ visible: true })).toHaveCount(0);
    expect(walks(wishes.at(-1))).toBe(true);
    await finger.lift(1);
    await still(server);
  });
  test('the switch answers to a finger that slides its knob all the way, and to nothing less', async ({
    page,
    server,
  }) => {
    const [knob, track] = [
      await page.locator('.psw .knob').boundingBox(),
      await page.locator('.psw .track').boundingBox(),
    ];
    if (!knob || !track) throw new Error('no switch');
    const [x, y, way] = [knob.x + knob.width / 2, knob.y + knob.height / 2, track.width - knob.width];
    for (const part of [0, 0.5, 0.8]) {
      await finger.down(1, [x, y]);
      await finger.move(1, [x - part * way, y]);
      await finger.lift(1);
    }
    await page.waitForTimeout(300);
    expect(server.robot.playing).toBeUndefined();
    await finger.down(1, [x, y]);
    await finger.move(1, [x - way, y]);
    await finger.lift(1);
    await expect.poll(() => server.robot.state().force).toBe('limp');
  });
});

test('the screen stays awake while this browser is in control', async ({ page, open }) => {
  await page.addInitScript(() => {
    const held = { count: 0 };
    Object.assign(globalThis, { held });
    Object.defineProperty(navigator, 'wakeLock', {
      value: {
        request: () => {
          held.count++;
          const release = () => {
            held.count--;
            return Promise.resolve();
          };
          return Promise.resolve({ release });
        },
      },
    });
  });
  const held = () => page.evaluate(() => (globalThis as unknown as { held: { count: number } }).held.count);
  await open('/', 'standing');
  expect(await held()).toBe(0);
  await keepStanding(page);
  await expect.poll(held).toBe(1);
  await hide(page); // that gives control back
  await expect.poll(held).toBe(0);
});
