// The robot in three dimensions by itself, as the mockups and the screens of the website use it: servos in the color of
// their temperature, a servo that others hide, and the hand that is led in the picture.
import { fileURLToPath } from 'node:url';
import type { Page } from '@playwright/test';
import { build } from 'vite';
import type { robot, Options } from '../fake/mockup/robot3d.ts';
import { expect, test } from './setup.ts';

type Robot = ReturnType<typeof robot>;
interface Here extends Window {
  r: Robot;
  told: { limit: string[]; chosen: (string | undefined)[]; led: unknown[]; draws: number };
}
let code = '';
test.beforeAll(async () => {
  const made = await build({ configFile: fileURLToPath(new URL('../fake/mockup/vite.config.ts', import.meta.url)), logLevel: 'warn', build: { write: false } });
  const [first] = [made].flat();
  const [chunk] = first && 'output' in first ? first.output : [];
  code = chunk?.type === 'chunk' ? chunk.code : '';
}); // prettier-ignore

async function start(page: Page, options: Options = {}) {
  const there = await page.evaluate(() => document.createElement('canvas').getContext('webgl2') !== null);
  test.skip(!there, 'NOT CHECKED: this browser has no WebGL here. Firefox needs a display: xvfb-run');
  await page.addInitScript(() => {
    const { getContext } = HTMLCanvasElement.prototype as { getContext: (...args: unknown[]) => unknown };
    HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, kind: string, how?: object) {
      return getContext.call(this, kind, { ...how, preserveDrawingBuffer: true });
    } as typeof HTMLCanvasElement.prototype.getContext;
  });
  await page.route('http://robot.test/**', (route) =>
    route.request().url().endsWith('.js')
      ? route.fulfill({ contentType: 'text/javascript', body: code })
      : route.fulfill({ contentType: 'text/html', body: '<!doctype html><body style="margin:0"><div id="robot" style="height:700px"></div>' }),
  ); // prettier-ignore
  await page.goto('http://robot.test/');
  await page.evaluate(async (options) => {
    const here = window as unknown as Here;
    const from = '/robot3d.js';
    const { robot: make } = (await import(from)) as { robot: typeof robot };
    const host = document.getElementById('robot');
    if (!host) return;
    here.told = { limit: [], chosen: [], led: [], draws: 0 };
    here.r = make(host, options);
    here.r.on('limit', (why) => here.told.limit.push(why));
    here.r.on('choose', (joint) => here.told.chosen.push(joint));
    here.r.on('hand', (to) => here.told.led.push(to));
  }, options);
  await expect(page.locator('canvas')).toBeVisible();
  await page.waitForFunction(() => (window as unknown as Here).r.ready());
}
const told = (page: Page) => page.evaluate(() => (window as unknown as Here).told);
const hand = (page: Page) => page.evaluate(() => (window as unknown as Here).r.hand());
/** How many points of the picture are red, as far as light and shade leave it. */
const redIn = (page: Page) =>
  page.locator('canvas').evaluate((canvas: HTMLCanvasElement) => {
    const flat = document.createElement('canvas');
    [flat.width, flat.height] = [canvas.width, canvas.height];
    const on = flat.getContext('2d');
    on?.drawImage(canvas, 0, 0);
    const { data } = on?.getImageData(0, 0, flat.width, flat.height) ?? { data: [] };
    let count = 0;
    for (let i = 0; i < data.length; i += 4) {
      const [r = 0, g = 0, b = 0] = [data[i], data[i + 1], data[i + 2]];
      if (r > 120 && g < 0.35 * r && b < 0.35 * r) count += 1;
    }
    return count;
  });
const middle = async (page: Page) => {
  const box = await page.locator('.handgrip').boundingBox();
  if (!box) throw new Error('no handle');
  return [box.x + box.width / 2, box.y + box.height / 2] as const;
};
const cold = Object.fromEntries(Array.from({ length: 24 }, (_, i) => [String(i + 1), 20]));

test('a servo has the color of its own limit, and one that is hidden is seen when it is chosen', async ({ page }) => {
  await start(page, { temps: { ...cold, 'Base turn': 80 } });
  await expect.poll(() => redIn(page)).toBeGreaterThan(0); // inside the body: only gaps show it
  const before = await redIn(page);
  await page.evaluate(() => (window as unknown as Here).r.set({ chosen: 'Base turn' }));
  await expect.poll(() => redIn(page)).toBeGreaterThan(3 * before);
  await page.evaluate(() => (window as unknown as Here).r.set({ chosen: '', temps: { 'Base turn': 20, Elbow: 65 } }));
  await expect.poll(() => redIn(page)).toBeGreaterThan(150);
});

test('a press names the servo, beside them none, and a turn presses nothing', async ({ page }) => {
  await start(page, { temps: { ...cold, 'Left front knee': 80 } });
  await expect.poll(() => redIn(page)).toBeGreaterThan(500);
  const at = await page.locator('canvas').evaluate((canvas: HTMLCanvasElement) => {
    const flat = document.createElement('canvas');
    [flat.width, flat.height] = [canvas.width, canvas.height];
    const on = flat.getContext('2d');
    on?.drawImage(canvas, 0, 0);
    const { data } = on?.getImageData(0, 0, flat.width, flat.height) ?? { data: [] };
    const found: number[] = [];
    for (let i = 0; i < data.length; i += 4) if ((data[i] ?? 0) > 120 && (data[i + 1] ?? 0) < 70 && (data[i + 2] ?? 0) < 70) found.push(i / 4);
    const one = found[Math.floor(found.length / 2)] ?? 0;
    const dot = canvas.width / canvas.clientWidth;
    return [(one % canvas.width) / dot, Math.floor(one / canvas.width) / dot] as const;
  }); // prettier-ignore
  await page.mouse.click(...at);
  await page.mouse.click(5, 5);
  expect((await told(page)).chosen).toEqual(['lf_lower', undefined]);
  const before = await hand(page);
  await page.mouse.move(...at);
  await page.mouse.down();
  await page.mouse.move(at[0] + 150, at[1], { steps: 5 });
  await page.mouse.up();
  expect((await told(page)).chosen).toHaveLength(2);
  expect((await told(page)).led).toEqual([]);
  expect((await hand(page)).up).toBeCloseTo(before.up, 2);
});

test('the hand follows its handle, and stays where it is when that is let go', async ({ page }) => {
  await start(page, { hand: '' });
  const from = await hand(page);
  const [x, y] = await middle(page);
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x, y - 60, { steps: 6 });
  await expect.poll(async () => (await hand(page)).up).toBeGreaterThan(from.up + 0.04);
  await page.mouse.up();
  const last = (await told(page)).led.at(-1);
  expect(last).toBeUndefined();
  // the last steps come in, then nothing moves
  let before = NaN;
  await expect(async () => {
    const { up } = await hand(page);
    const same = Math.abs(up - before) < 0.002;
    before = up;
    expect(same).toBe(true);
  }).toPass();
  const led = (await told(page)).led.length;
  await page.mouse.move(x + 100, y + 100, { steps: 5 });
  expect((await told(page)).led).toHaveLength(led);
});

test('at the robot itself the hand stops, and says so', async ({ page }) => {
  await start(page, { hand: '' });
  const [x, y] = await middle(page);
  await page.mouse.move(x, y);
  await page.mouse.down();
  const box = await page.locator('canvas').boundingBox();
  await page.mouse.move((box?.width ?? 0) / 2, y + 250, { steps: 20 });
  await expect(page.locator('.handgrip')).toHaveClass(/barred/);
  await expect.poll(async () => (await told(page)).limit.at(-1)).toMatch(/^The hand would hit|is at its limit|does not reach/);
  await page.mouse.up();
  await expect(page.locator('.handgrip')).not.toHaveClass(/barred/);
}); // prettier-ignore

test('a small picture stands still under the finger that leads the hand, and fits the robot again after it', async ({ page }) => {
  await start(page, { hand: '', small: true });
  const top = 100; // the finger leaves the picture, but not the window: outside it Firefox tells a test's mouse nothing
  await page.evaluate((px) => (document.body.style.marginTop = `${px}px`), top);
  /** whether the hand is led, and where the legs end in the lowest fifth, which the arm does not reach */
  const feet = () =>
    page.locator('canvas').evaluate((canvas: HTMLCanvasElement) => {
      const flat = document.createElement('canvas');
      [flat.width, flat.height] = [canvas.width, Math.round(canvas.height / 5)];
      const on = flat.getContext('2d');
      on?.drawImage(canvas, 0, flat.height - canvas.height);
      const { data } = on?.getImageData(0, 0, flat.width, flat.height) ?? { data: [] };
      const legs = Array.from({ length: data.length / 4 }, (_, i) => i).filter((i) => Math.abs((data[4 * i] ?? 0) - (data[0] ?? 0)) > 20);
      const across = legs.map((i) => i % flat.width);
      const ends = [across.reduce((a, b) => Math.min(a, b)), across.reduce((a, b) => Math.max(a, b)), Math.floor((legs.at(-1) ?? 0) / flat.width)];
      return { led: document.querySelector('.handgrip.on') !== null, ends };
    });
  const from = await hand(page);
  const [x, y] = await middle(page);
  const { ends } = await feet();
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x, top - 40, { steps: 10 });
  await expect.poll(async () => (await hand(page)).up).toBeGreaterThan(from.up + 0.1);
  await expect.poll(async () => (await middle(page))[1]).toBeLessThan(top); // the handle has left the picture with the finger
  const now = await feet();
  expect(now.led).toBe(true);
  for (const [k, end] of ends.entries()) expect(Math.abs((now.ends[k] ?? NaN) - end)).toBeLessThanOrEqual(2); // a servo trembles a little
  await page.mouse.up();
  await expect.poll(async () => (await middle(page))[1]).toBeGreaterThan(top);
}); // prettier-ignore

test('a hand that cannot be led says why, and without permission there is no handle', async ({ page }) => {
  await start(page, { hand: 'Take control first' });
  const from = await hand(page);
  const [x, y] = await middle(page);
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x, y - 60, { steps: 6 });
  await page.mouse.up();
  const { limit, led } = await told(page);
  expect(limit).toContain('Take control first');
  expect(led).toEqual([]);
  expect((await hand(page)).up).toBeCloseTo(from.up, 2);
  await page.evaluate(() => (window as unknown as Here).r.set({ hand: undefined }));
  await expect(page.locator('.handgrip')).toBeHidden();
});

test('two fingers: one leads the hand, one turns the robot, and each ends only its own', async ({ page, browserName }) => {
  test.skip(browserName !== 'chromium', 'only Chromium lets a test use two fingers');
  await start(page, { hand: '' });
  const cdp = await page.context().newCDPSession(page);
  const touch = (type: 'touchStart' | 'touchMove' | 'touchEnd', ...points: (readonly [number, number, number])[]) =>
    cdp.send('Input.dispatchTouchEvent', { type, touchPoints: points.map(([id, x, y]) => ({ id, x, y })) });
  const [x, y] = await middle(page);
  await touch('touchStart', [0, x, y]);
  await touch('touchStart', [0, x, y], [1, 300, 600]);
  const turned = () => page.locator('.ahead').getAttribute('style');
  const first = await turned();
  await touch('touchMove', [0, x, y], [1, 290, 600]); // from here on it is a turn and no press
  await touch('touchMove', [0, x, y], [1, 260, 600]);
  await expect.poll(turned).not.toBe(first);
  await expect(page.locator('.ahead')).toBeVisible(); // or it would keep its last place
  await touch('touchEnd', [1, 260, 600]); // the finger that turns is up
  await expect(page.locator('.handgrip')).toHaveClass(/on/);
  const still = await turned();
  const from = await hand(page);
  const now = await middle(page);
  await touch('touchMove', [0, now[0], now[1] - 70]);
  await touch('touchMove', [0, now[0], now[1] - 80]);
  await expect.poll(async () => (await hand(page)).up).toBeGreaterThan(from.up + 0.02);
  expect(await turned()).toBe(still);
  await touch('touchEnd');
  await expect(page.locator('.handgrip')).not.toHaveClass(/on/);
}); // prettier-ignore

test('between two reports of the robot the joints run on and do not jump', async ({ page }) => {
  await page.clock.install(); // the time of the page is turned by hand, so a slow computer draws the same pictures
  await start(page, { hand: '', every: 100 });
  await page.evaluate(() => (window as unknown as Here).r.move({ up: 1 }));
  await page.clock.pauseAt(Date.now() + 60_000);
  await page.evaluate(() => (window as unknown as Here).r.move({ up: -1 }));
  await page.clock.runFor(500);
  const heights: number[] = [];
  for (let i = 0; i < 30; i++) {
    await page.clock.runFor(20);
    heights.push(await page.locator('.handgrip').evaluate((el) => parseFloat(el.style.top)));
  }
  const steps = heights.slice(1).map((y, i) => y - (heights[i] ?? 0));
  expect(Math.min(...steps)).toBeGreaterThan(0); // 30 pictures, 6 reports
});

test('it costs few draws, and none while nothing changes', async ({ page }) => {
  await page.addInitScript(() => {
    const { drawElements } = WebGL2RenderingContext.prototype as { drawElements: (this: WebGL2RenderingContext, ...args: number[]) => void }; // prettier-ignore
    const frames = new Map<number, number>();
    Object.assign(window, { frames });
    let frame = 0;
    const next = window.requestAnimationFrame.bind(window);
    window.requestAnimationFrame = (run) => next((t) => { frame += 1; run(t); }); // prettier-ignore
    WebGL2RenderingContext.prototype.drawElements = function (this: WebGL2RenderingContext, ...args: number[]) {
      frames.set(frame, (frames.get(frame) ?? 0) + 1);
      drawElements.apply(this, args);
    };
  });
  await start(page, { temps: cold });
  const frames = () => page.evaluate(() => [...(window as unknown as { frames: Map<number, number> }).frames.values()]);
  await expect.poll(async () => Math.max(...(await frames()))).toBeGreaterThan(10);
  expect(Math.max(...(await frames()))).toBeLessThan(40); // 89 parts
  const before = (await frames()).length;
  await page.evaluate(() => new Promise((done) => {
    (window as unknown as Here).r.on('state', (() => { let n = 0; return () => { if (++n === 20) done(0); }; })());
  })); // prettier-ignore
  expect(await frames()).toHaveLength(before);
});
