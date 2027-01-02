// A test gets a fake robot of its own, served with the built page as the real robot serves it.
import { test as base, expect as plain, type Locator, type Page } from '@playwright/test';
import { SCENARIOS } from '../fake/scenarios.ts';
import { FakeServer } from '../fake/server.ts';
import { once, World } from './world.ts';

/** The time of the test that runs now; none where the robot or the browser has a clock that nobody can turn. */
let world: World | undefined;
/** Time goes on for the pages and the robot. Between two waits it stands still. */
export const pass = async (ms: number) => {
  if (!world) throw new Error('no clock to turn here');
  await world.pass(ms);
};

type Checks = Record<string, (...args: unknown[]) => unknown> & { not: Checks };
/** The checks of Playwright that wait: each is made once, then time goes on a little, and it is made again. */
const waiting = (on: World, make: () => Promise<{ checks: Checks }>, not = false): unknown =>
  new Proxy({}, {
    get: (_, name: string) =>
      name === 'not'
        ? waiting(on, make, !not)
        : (...args: unknown[]) =>
            on.until(async () => {
              const { checks } = await make();
              await (not ? checks.not : checks)[name]?.(...args);
            }),
  }); // prettier-ignore
const isSeen = (it: unknown) => typeof it === 'object' && it !== null && ('boundingBox' in it || 'goto' in it);
/** `expect` of Playwright, and while it waits the time of this test goes on. */
export const expect = new Proxy(plain, {
  apply: (_, self, [it, message]: [unknown, string?]) =>
    world && isSeen(it)
      ? waiting(world, () => Promise.resolve({ checks: once(it, message) as unknown as Checks }))
      : (Reflect.apply(plain, self, [it, message]) as unknown),
  get: (_, name) =>
    world && name === 'poll'
      ? (ask: () => unknown, message?: string) =>
          waiting(world as World, async () => ({ checks: plain(await ask(), message) as unknown as Checks }))
      : (Reflect.get(plain, name) as unknown),
});
/** What is done to a thing on the page waits for it as `expect` does: until it is there and, for a press, not dimmed. */
function waitFirst(page: Page) {
  const all = Object.getPrototypeOf(page.locator('html')) as Record<string, (...args: unknown[]) => unknown> & {
    waits?: true;
  };
  if (all.waits) return;
  all.waits = true;
  const presses = ['click', 'dblclick', 'tap', 'hover', 'check', 'fill', 'selectOption'];
  for (const name of [
    ...presses,
    'focus',
    'evaluate',
    'boundingBox',
    'scrollIntoViewIfNeeded',
    'innerText',
    'getAttribute',
    'dispatchEvent',
  ]) {
    const act = all[name];
    all[name] = async function (this: Locator, ...args) {
      const forced = args.some((a) => typeof a === 'object' && a !== null && 'force' in a);
      await world?.until(async () => {
        if (!presses.includes(name) || forced) return once(this).toBeAttached();
        await once(this).toBeVisible();
        await once(this).toBeEnabled();
      });
      return act?.apply(this, args);
    };
  }
}
interface Place {
  server: FakeServer;
  /** opens a screen with the robot in a situation, known to this browser unless `first`; Home shows its keys */
  open: (
    path?: string,
    state?: string,
    options?: {
      first?: boolean;
      controls?: 'joysticks' | 'keyboard';
      /** what the browser has kept */
      stored?: Record<string, string>;
    },
  ) => Promise<void>;
}
interface Options {
  folder: string;
  /** whether the test turns the time; not where it starts a browser of its own */
  turned: boolean;
}
/** `again`: the address of a server that was closed, as a robot that is switched on again has it. */
export async function serve(
  folder = '../../robots/rospider/',
  options: ConstructorParameters<typeof FakeServer>[1] = { open: true },
  again?: number,
): Promise<FakeServer> {
  for (;;) {
    try {
      // Port 0: a free one of the system's choice, never one between 9000 and 9999 that a simulated robot will listen at.
      const server = new FakeServer(new URL(folder, import.meta.url), { clock: world?.clock, ...options });
      await server.listen(again ?? 0);
      if (world) world.servers.add(server);
      else server.ends.signal.addEventListener('abort', server.clock.live());
      return server;
    } catch (error) {
      if ((error as { code?: string }).code !== 'EADDRINUSE') throw error;
    }
  }
}
export const test = base.extend<Place & Options & { time: World | undefined }>({
  folder: ['../../robots/rospider/', { option: true }],
  turned: [true, { option: true }],
  time: [
    async ({ turned, context, page }, use) => {
      waitFirst(page);
      world = turned ? new World() : undefined;
      await world?.join(context);
      await use(world);
      world = undefined;
    },
    { auto: true },
  ],
  // auto: it outlives the page, or the picture of every page that failed says "Connection lost"
  server: [
    async ({ folder, time }, use) => {
      const server = await serve(folder, { open: true, clock: time?.clock });
      await use(server);
      await server.close();
    },
    { auto: true },
  ],
  open: async ({ page, server }, use) => {
    const wrong: string[] = [];
    page.on('pageerror', (error) => wrong.push(error.message));
    page.on('console', (message) => {
      // a robot that does not answer is a situation of some tests, and the browser reports it by itself
      if (
        message.type() === 'error' &&
        !/Failed to load|WebSocket|can.t establish|connection|Cross-Origin|access control/i.test(message.text())
      )
        wrong.push(message.text());
    });
    page.on('request', (request) => {
      const url = request.url();
      if (!url.startsWith(server.url) && !url.startsWith('blob:')) wrong.push(`asks another address: ${url}`);
    });
    await use(async (path = '/', state = 'lying', { first = false, controls = 'keyboard', stored = {} } = {}) => {
      const scenario = SCENARIOS[state];
      if (!scenario) throw new Error(`no state ${state}`);
      scenario(server);
      if (first) server.open = false;
      else
        await page.addInitScript(
          ([name, stored]) => {
            localStorage.setItem(`used ${name}`, 'yes');
            localStorage.setItem('told', 'yes');
            for (const [key, value] of Object.entries(stored))
              if (!localStorage.getItem(key)) localStorage.setItem(key, value);
          },
          [server.robot.info.name, { controls, ...stored }] as const,
        );
      await page.goto(server.url + path);
      if (!first) await expect(page.locator('.bar .item').filter({ visible: true }).first()).toBeVisible();
    });
    expect(wrong).toEqual([]);
  },
});
/** What the browser does when another tab is in front. */
export const hide = (page: Page) =>
  page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { value: true, configurable: true });
    document.dispatchEvent(new Event('visibilitychange'));
  });
export const keepStanding = async (page: Page) => {
  await page.getByRole('button', { name: 'Keep standing' }).click();
  await expect(page.getByRole('button', { name: 'Keep standing' })).toHaveCount(0);
  await expect(page.locator('.bar')).toContainText('Standing'); // the button goes away, too, when the robot lies down
};
/** The list of the screens stands beside the screen or lies behind "Menu". */
export const menuOf = async (page: Page) => {
  const menu = page.getByRole('navigation', { name: 'Screens' });
  if (!(await menu.isVisible())) await page.getByRole('button', { name: 'Menu' }).click();
  return menu;
};
export const goTo = async (page: Page, name: string) =>
  (await menuOf(page)).getByRole('button', { name: new RegExp(`^${name}`) }).click();
/** In the first second of a stop "Clear stop" does nothing. */
export const clearable = (page: Page) =>
  expect(page.locator('.msg').getByRole('button', { name: 'Clear stop' })).toBeEnabled();
/** The middle of an element, for the mouse. */
export async function middle(page: Page, name: string | RegExp): Promise<[number, number]> {
  const button =
    name === 'Stop'
      ? page.locator('#stop')
      : name === 'Clear stop'
        ? page.locator('.msg .act')
        : page.getByRole('button', { name, exact: true });
  await button.scrollIntoViewIfNeeded(); // the mouse does not reach what is outside the window
  const box = await button.boundingBox();
  if (!box) throw new Error(`${String(name)} is not there`);
  return [box.x + box.width / 2, box.y + box.height / 2];
}
export const holdMouse = async (page: Page, name: string) => {
  await page.mouse.move(...(await middle(page, name)));
  await page.mouse.down();
};
/** From now on notes whether the page ever shows this text. The function returned tells it. */
export async function shows(page: Page, text: string): Promise<() => Promise<boolean>> {
  await page.evaluate((wanted) => {
    new MutationObserver(() => {
      if (document.body.innerText.includes(wanted)) document.body.dataset[btoa(wanted).replace(/\W/g, '')] = 'seen';
    }).observe(document.body, { subtree: true, childList: true, characterData: true });
  }, text);
  return () => page.evaluate((w) => btoa(w).replace(/\W/g, '') in document.body.dataset, text);
}
/** Presses a "Hold to ..." button until it acts. */
export const hold = async (page: Page, name: string) => {
  await holdMouse(page, name);
  await pass(1000);
  await page.mouse.up();
};
/** Opens the panel of body or arm on Home, or closes it. */
export const panelOf = (page: Page, name: 'Body' | 'Arm and gripper') =>
  page.locator('.tools').getByRole('button', { name, exact: true }).click();
export const posture = (page: Page) => page.getByRole('switch', { name: 'Standing' });
/** Drags the knob of the switch with the mouse, `part` of the way to its other end, and lets go unless `keep`. */
export const slide = async (page: Page, to: 'stand up' | 'lie down', part = 1, keep = false) => {
  await expect(posture(page)).not.toHaveAttribute('aria-disabled');
  await posture(page).scrollIntoViewIfNeeded();
  // after a slide that was too short the knob runs back: wait until it rests, or its place is wrong
  await page.locator('.psw .knob').hover({ trial: true });
  const [knob, track] = [
    await page.locator('.psw .knob').boundingBox(),
    await page.locator('.psw .track').boundingBox(),
  ];
  if (!knob || !track) throw new Error('no switch');
  const [x, y] = [knob.x + knob.width / 2, knob.y + knob.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + (to === 'stand up' ? 1 : -1) * part * (track.width - knob.width), y, { steps: 5 });
  if (!keep) await page.mouse.up();
};
/** Holds a key for so many milliseconds. */
export const press = async (page: Page, key: string, ms: number) => {
  await page.keyboard.down(key);
  await pass(ms);
  await page.keyboard.up(key);
};
/** A player that stands still at the first picture is not enough. */
export async function plays(page: Page, least: number) {
  const video = page.locator('.shot video');
  await video.evaluate(async (v: HTMLVideoElement) => {
    v.muted = true;
    await v.play();
  });
  await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime)).toBeGreaterThan(least);
  expect(await video.evaluate((v: HTMLVideoElement) => v.error)).toBeNull();
}
export type Point = [x: number, y: number];
/** Fingers by their numbers, as the browser itself gets them from the glass: in Chromium only. */
export async function glass(page: Page) {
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
    /** As a thumb goes, in short steps: after one jump the browser still takes the taps of the other fingers for new ones. */
    move: async (id: number, at: Point) => {
      const from = on.get(id) ?? at;
      const steps = Math.ceil(Math.hypot(at[0] - from[0], at[1] - from[1]) / 5) || 1;
      for (let n = 1; n <= steps; n++) {
        on.set(id, [from[0] + ((at[0] - from[0]) * n) / steps, from[1] + ((at[1] - from[1]) * n) / steps]);
        await send('touchMove', on);
      }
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
