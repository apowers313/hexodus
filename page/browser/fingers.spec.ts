// Every control follows its own finger. Only Chromium lets a test put two fingers on the glass at once.
import type { Page } from '@playwright/test';
import type { FakeServer } from '../fake/server.ts';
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
  await open('/drive', 'standing');
  await keepStanding(page);
  await page.evaluate(() => {
    const seen: string[] = [];
    addEventListener('click', (e) => seen.push(`${(e.target as Element).closest('button')?.textContent}`), true);
    Object.assign(globalThis, { seen });
  });
  await page.getByRole('button', { name: 'Fast', exact: true }).tap();
  await expect(page.getByRole('button', { name: 'Fast', exact: true })).toHaveAttribute('aria-pressed', 'true');
  const keys = page.getByRole('switch', { name: 'Keyboard control' });
  await keys.tap();
  await expect(keys).toHaveAttribute('aria-checked', 'false'); // a second click would have turned it back
  await page.getByRole('button', { name: /^All keys/ }).tap();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.getByRole('button', { name: 'Close', exact: true }).last().tap();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(await page.evaluate(() => (globalThis as unknown as { seen: string[] }).seen.length)).toBe(4);
});

test.describe('two fingers', () => {
  test.skip(({ browserName }) => browserName !== 'chromium', 'the test tool gives the other browsers one finger only');
  let wishes: Wish[] = [];
  test.beforeEach(async ({ page, open, server }) => {
    await open('/drive', 'standing');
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
    await finger.down(2, await middle(page, 'Turn the arm left'));
    await expect.poll(() => wishes.some((w) => walks(w) && w.joints)).toBe(true);
    await finger.lift(1);
    await expect.poll(() => walks(wishes.at(-1))).toBe(false);
    await pressed(page, 'Turn the arm left');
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
    await expect.poll(() => wishes.at(-1)?.velocity?.[0]).toBe(robot.info.max_speed?.[0]);
    await finger.tap(2, await middle(page, 'Open'));
    await expect.poll(grip).toBeGreaterThan(at + 0.1);
    await finger.tap(2, await middle(page, 'Straight up'));
    await expect(page.locator('.toast')).toHaveText('Let go of the walking and body controls first');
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
    const main = page.locator('main');
    const box = await main.boundingBox();
    if (!box) throw new Error('no screen');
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
        await finger.tap(3, await middle(page, /^All keys/));
        await expect(page.getByRole('dialog')).toBeVisible();
      },
    ],
  ];
  for (const [what, happens] of lost)
    test(`both end at once when ${what}`, async ({ page, server }) => {
      const finger = await glass(page);
      await finger.down(1, await middle(page, 'Walk forward'));
      await finger.down(2, await middle(page, 'Turn the arm left'));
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
    const box = await page.locator('.steer .around').boundingBox();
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
    await expect(page.locator('.steer')).toBeVisible();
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
