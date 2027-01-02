// Home as a whole: the picture stays free, the two panels over it, and the notes in the picture.
import type { Page } from '@playwright/test';
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, keepStanding, middle, panelOf, test, pass } from './setup.ts';

const map = (page: Page) => page.getByRole('region', { name: 'Lidar map' });
const model = (page: Page) => page.getByRole('region', { name: 'Robot model' });
const press = (page: Page, name: string | RegExp) => page.getByRole('button', { name }).click();
const focus = (page: Page, name: string) => page.getByRole('slider', { name }).focus();
const width = async (of: ReturnType<typeof map>) => (await of.boundingBox())?.width ?? 0;
const bothOpen = { 'panel map': '{"open":true}', 'panel robot': '{"open":true}' };

/** Shares of the camera picture, as it is drawn, that something lies on. What only takes touches hides nothing. */
const covered = (page: Page) =>
  page.evaluate(() => {
    const box = document.querySelector('.cam')?.getBoundingClientRect() ?? new DOMRect();
    const k = Math.min(box.width / 640, box.height / 400);
    const [x0, y0] = [box.left + (box.width - 640 * k) / 2, box.top + (box.height - 400 * k) / 2];
    const clear = [...document.querySelectorAll<HTMLElement>('.reach')];
    for (const el of clear) el.style.pointerEvents = 'none';
    let [all, hidden] = [0, 0];
    for (let y = y0 + 3; y < y0 + 400 * k; y += 6)
      for (let x = x0 + 3; x < x0 + 640 * k; x += 6) {
        const top = document.elementFromPoint(x, y);
        if (!top) continue;
        all += 1;
        if (!top.closest('.cam') && !top.matches('.home, .sight, .dash, .pad, .mid, .trays, .rows, .tools')) hidden += 1;
      }
    for (const el of clear) el.style.pointerEvents = '';
    return hidden / all;
  }); // prettier-ignore

test.describe('on a phone', () => {
  test.use({ hasTouch: true, viewport: { width: 844, height: 390 } });

  test('sideways an open group and the row leave half of the picture free, on the smallest phones a third', async ({ page, open }) => {
    await open('/', 'standing', { controls: 'joysticks', stored: bothOpen });
    await keepStanding(page);
    for (const [width, height, most] of [[844, 390, 0.5], [667, 375, 0.65], [760, 320, 0.66]] as const) {
      await page.setViewportSize({ width, height });
      for (const tray of ['Body', 'Arm and gripper'] as const) {
        await panelOf(page, tray);
        await expect(page.locator('.pan')).toHaveCount(0); // the panels wait
        expect.soft(await covered(page), `${tray} at ${width} x ${height}`).toBeLessThanOrEqual(most);
        await page.locator('.shut').filter({ visible: true }).click();
      }
    }
  }); // prettier-ignore

  test('both panels start closed, and upright a press opens one at a time', async ({ page, open }) => {
    const files: string[] = [];
    page.on('request', (r) => files.push(r.url()));
    await page.setViewportSize({ width: 390, height: 844 });
    await open('/', 'lying');
    await expect(page.locator('.panchip')).toHaveCount(2);
    await expect(page.locator('.pan')).toHaveCount(0);
    expect(files.filter((f) => f.includes('/assets/model'))).toEqual([]); // not fetched before somebody opens it
    await press(page, /^Show map/);
    await expect(map(page)).toBeVisible();
    await press(page, /^Show robot model/);
    await expect(model(page)).toBeVisible();
    await expect(map(page)).toHaveCount(0);
    // moved to the other corner, where the waiting one belongs, it changes places with it and stays in sight
    await focus(page, 'Position of the robot model');
    await page.keyboard.press('ArrowLeft');
    await expect(model(page)).toHaveAttribute('data-corner', 'l');
    await expect(map(page)).toHaveCount(0);
  });

  test('the cross and the corner of a panel take a finger at every width, and the stripes stay small', async ({ page, open }) => {
    const tiny = '{"open":true,"w":60,"h":60}';
    await open('/', 'standing', { controls: 'joysticks' });
    for (const [stored, size] of [[bothOpen, 180], [{ 'panel map': tiny, 'panel robot': tiny }, 120]] as const) {
      await page.evaluate((kept) => { for (const [k, v] of Object.entries(kept)) localStorage.setItem(k, v); }, stored);
      await page.reload();
      for (const [panel, what] of [[map(page), 'map'], [model(page), 'robot model']] as const) {
        await expect.poll(() => width(panel)).toBeCloseTo(size, 0);
        const box = await panel.boundingBox();
        const sign = await panel.getByRole('button', { name: `Close ${what}` }).boundingBox();
        const grip = await panel.locator('.grip').boundingBox();
        if (!box || !sign || !grip) throw new Error('not there');
        expect(Math.min(sign.width, sign.height)).toBeGreaterThanOrEqual(44);
        expect(sign.x + sign.width).toBeLessThanOrEqual(box.x + box.width);
        expect(Math.max(grip.width, grip.height)).toBeLessThanOrEqual(14);
        // 42 pixels from either edge the corner still takes the finger
        const x = (await panel.getAttribute('data-corner')) === 'l' ? box.x + box.width - 42 : box.x + 42;
        expect(await page.evaluate(([x, y]) => document.elementFromPoint(x, y)?.className, [x, box.y + box.height - 42] as const)).toBe('grip');
      }
    }
  }); // prettier-ignore
});

test('a panel is closed, brought back and resized, and the device keeps it', async ({ page, open }) => {
  await open('/', 'lying');
  await expect(map(page).locator('p, footer, dl')).toHaveCount(0); // no text but its title, and what is drawn
  const before = await width(map(page));
  const corner = await map(page).locator('.grip').boundingBox();
  if (!corner) throw new Error('no corner');
  await page.mouse.move(corner.x + 6, corner.y + 6);
  await page.mouse.down();
  await page.mouse.move(corner.x + 79, corner.y + 43, { steps: 5 });
  await page.mouse.up();
  await expect.poll(() => width(map(page))).toBeCloseTo(before + 73, 0);
  const large = await width(map(page));
  await press(page, 'Close robot model');
  await expect(model(page)).toHaveCount(0);
  await page.reload();
  await expect(map(page)).toBeVisible();
  await expect.poll(() => width(map(page))).toBe(large);
  await expect(model(page)).toHaveCount(0);
  await press(page, 'Show robot model');
  await expect(model(page)).toBeVisible();
  await press(page, 'Close map');
  // the small button keeps the distance, and says the direction too
  await expect(page.getByRole('button', { name: /^Show map\. Nearest object 0\.4\d m, ahead left$/ })).toHaveText(/^Map 0\.4\d m$/);
}); // prettier-ignore

test('a panel goes to the other corner by its title, and never leaves the picture on the way', async ({ page, open }) => {
  await open('/', 'lying');
  const corner = async (of: ReturnType<typeof map>, is: 'l' | 'r') => {
    await expect(of).toHaveAttribute('data-corner', is);
    await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
  };
  await corner(map(page), 'l');
  const take = async (to: (title: { x: number; y: number }) => [number, number]) => {
    const title = await map(page).locator('header b').boundingBox();
    if (!title) throw new Error('no title');
    await page.mouse.move(title.x + 5, title.y + 5);
    await page.mouse.down();
    await page.mouse.move(...to(title), { steps: 5 });
    const [pan, sight] = [await map(page).boundingBox(), await page.locator('.home .sight').boundingBox()];
    if (!pan || !sight) throw new Error('no map');
    expect(pan.x).toBeGreaterThanOrEqual(sight.x - 1);
    expect(pan.y).toBeGreaterThanOrEqual(sight.y - 1);
    expect(pan.x + pan.width).toBeLessThanOrEqual(sight.x + sight.width + 1);
    expect(pan.y + pan.height).toBeLessThanOrEqual(sight.y + sight.height + 1);
    await page.mouse.up();
  };
  await take(({ x, y }) => [x + 205, y + 25]); // not half of the way
  await corner(map(page), 'l');
  await take(() => [1435, 2]); // onto STOP
  await corner(map(page), 'r');
  await expect(model(page)).toBeVisible();
  await take(() => [2, 850]);
  await corner(map(page), 'l');
  await page.reload();
  await corner(map(page), 'l');
}); // prettier-ignore

test('with the keys alone a panel is moved and resized, and the robot stays as it is', async ({ page, open, server }) => {
  await open('/', 'standing');
  await keepStanding(page);
  const size = async () => { const b = await model(page).boundingBox(); return b && [Math.round(b.width), Math.round(b.height)]; };
  const before = await size();
  if (!before) throw new Error('no model');
  const [w = 0, h = 0] = before;
  const corner = page.getByRole('slider', { name: 'Size of the robot model' });
  await focus(page, 'Size of the robot model');
  await page.keyboard.press('ArrowLeft'); // its corner is at the left: away from the robot is wider
  await page.keyboard.press('ArrowDown');
  await expect.poll(size).toEqual([w + 16, h + 16]);
  await expect(corner).toHaveAttribute('aria-valuetext', `${w + 16} by ${h + 16}`);
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('ArrowUp');
  await expect.poll(size).toEqual(before);
  await focus(page, 'Position of the robot model');
  await page.keyboard.press('ArrowRight'); // it is there
  await expect(model(page)).toHaveAttribute('data-corner', 'r');
  await page.keyboard.press('ArrowLeft');
  await expect(model(page)).toHaveAttribute('data-corner', 'l');
  await expect(page.getByRole('slider', { name: 'Position of the robot model' })).toHaveAttribute('aria-valuetext', 'Left');
  await expect(map(page)).toBeVisible();
  await pass(300);
  expect(server.robot.status).toBe('ready'); // the arrow keys tilt the body elsewhere
}); // prettier-ignore

test('the corner of a panel resizes it, and moves nothing', async ({ page, open, server }) => {
  await open('/', 'standing');
  await keepStanding(page);
  const before = await width(model(page));
  const grip = await model(page).locator('.grip').boundingBox();
  if (!grip) throw new Error('no corner');
  const [x, y] = [grip.x + grip.width / 2, grip.y + grip.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x - 80, y + 40, { steps: 5 });
  await page.mouse.up();
  await expect.poll(() => width(model(page))).toBeGreaterThan(before + 40);
  expect(server.robot.status).toBe('ready');
  expect(await page.evaluate(() => String(getSelection()))).toBe('');
});

test.describe('upright', () => {
  test.use({ hasTouch: true });
  for (const [width, height] of [[390, 844], [390, 664], [375, 667], [320, 568]] as const)
    test(`what the picture says lies over no panel and not over its middle, at ${width} x ${height}`, async ({ page, open }) => {
      await page.setViewportSize({ width, height });
      await open('/', 'aside', { controls: 'joysticks' });
      await keepStanding(page);
      for (const show of ['', /^Show robot model/, /^Show map/]) {
        if (show) await press(page, show);
        await expect(page.locator('.pan')).toHaveCount(show ? 1 : 0);
        await expect(page.locator('.vnote')).toContainText('Camera looks');
        await pass(200);
        const over = await page.evaluate(() => {
          const note = document.querySelector('.vnote')?.getBoundingClientRect();
          const sight = document.querySelector('.home .cam')?.getBoundingClientRect();
          if (!note || !sight) return ['nothing to see'];
          const [x, y] = [sight.left + sight.width / 2, sight.top + sight.height / 2];
          const hits = [...document.querySelectorAll('.pan, .panchip, .tools')].filter((e) => {
            const r = e.getBoundingClientRect();
            return r.left < note.right && note.left < r.right && r.top < note.bottom && note.top < r.bottom;
          });
          return [...hits.map((e) => e.className), ...(note.left < x && x < note.right && note.top < y && y < note.bottom ? ['the middle'] : [])];
        });
        expect(over, String(show)).toEqual([]);
      }
      // with a group open the picture is too low for it
      await panelOf(page, 'Body');
      await expect(page.locator('.vnote')).toHaveCount(0);
    });
}); // prettier-ignore

// both in their own corners, each in the other's, and both in one
for (const [mapAt, robotAt] of [['l', 'r'], ['r', 'l'], ['l', 'l'], ['r', 'r']] as const)
  for (const by of ['a mouse', 'a finger'])
    test.describe(`map ${mapAt}, robot ${robotAt}`, () => {
      test.use({ hasTouch: by === 'a finger', viewport: { width: 1366, height: 768 } });
      test(`each panel is resized by its corner, laid out for ${by}`, async ({ page, open }) => {
        const at = (corner: string, n: number) => JSON.stringify({ open: true, corner, at: n });
        await open('/', 'standing', { controls: 'joysticks', stored: { 'panel map': at(mapAt, 1), 'panel robot': at(robotAt, 2) } });
        await keepStanding(page);
        for (const [panel, what, corner] of [[map(page), 'map', mapAt], [model(page), 'robot model', robotAt]] as const) {
          const size = async () => { await pass(200); const b = await panel.boundingBox(); return b ? [b.width, b.height] as const : ([0, 0] as const); };
          for (const way of [-1, 1]) { // smaller, then larger
            const before = await size();
            const grip = await panel.locator('.grip').boundingBox();
            if (!grip) throw new Error('no corner');
            const [x, y] = [grip.x + grip.width / 2, grip.y + grip.height / 2];
            expect(await page.evaluate(([x, y]) => document.elementFromPoint(x, y)?.className, [x, y] as const)).toBe('grip'); // nothing lies over it
            await page.mouse.move(x, y);
            await page.mouse.down();
            await page.mouse.move(x + (corner === 'l' ? 40 : -40) * way, y + 30 * way, { steps: 5 });
            await page.mouse.up();
            const after = await size();
            expect((after[0] - before[0]) * way, `${what}, width`).toBeGreaterThan(20);
            expect((after[1] - before[1]) * way, `${what}, height`).toBeGreaterThan(15);
          }
        }
      });
    }); // prettier-ignore

test('a panel keeps its new size when the browser was too busy to draw it before the corner was let go', async ({ page, open }) => {
  await open('/', 'lying');
  const before = await width(model(page));
  await model(page).locator('.grip').evaluate((grip) => {
    Element.prototype.setPointerCapture = () => undefined; // there is no such pointer
    const { x, y } = grip.getBoundingClientRect();
    const at = (kind: string, dx: number) => grip.dispatchEvent(new PointerEvent(kind, { bubbles: true, pointerId: 7, clientX: x + dx, clientY: y }));
    at('pointerdown', 0);
    at('pointermove', -80);
    at('lostpointercapture', -80);
  });
  await pass(500);
  expect(await width(model(page))).toBeGreaterThan(before + 40);
}); // prettier-ignore

test('a touch on the map does not walk, and on a small map a drag says what to do', async ({ page, open, server }) => {
  await open('/', 'standing', { stored: { 'panel map': '{"open":true,"w":190}' } });
  await keepStanding(page);
  const drag = async () => {
    const box = await page.locator('.lidarmap').boundingBox();
    if (!box) throw new Error('no map');
    const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 3, y - 4); // a hand that settles
    await pass(200);
    expect(server.robot.status).toBe('ready');
    await page.mouse.move(x, y - 50, { steps: 4 });
  };
  await drag();
  await expect(page.locator('.toast')).toHaveText('Enlarge the map to walk by dragging');
  expect(server.robot.status).toBe('ready');
  await page.mouse.up();
  await focus(page, 'Size of the map');
  await page.keyboard.press('ArrowRight');
  await drag();
  await expect.poll(() => server.robot.status).toBe('moving');
  await page.mouse.up();
  await expect.poll(() => server.robot.status).toBe('ready');
});

test('with Keyboard the keys of walking are in sight, and those of body and arm in their panels', async ({ page, open }) => {
  await page.setViewportSize({ width: 1000, height: 600 });
  await open('/', 'standing', { controls: 'keyboard' });
  await keepStanding(page);
  await expect(page.locator('.stick')).toHaveCount(0);
  const keys = () => page.locator('.dash kbd').filter({ visible: true }).evaluateAll((all) => new Set(all.map((k) => k.textContent || k.ariaLabel)).size);
  await expect.poll(keys).toBe(6);
  await panelOf(page, 'Body');
  await expect.poll(keys).toBe(6 + 7);
  await panelOf(page, 'Arm and gripper');
  await expect.poll(keys).toBe(6 + 18);
  await expect(page.locator('.dash .group').filter({ visible: true })).toHaveCount(2); // the one takes the place of the other
  await page.getByRole('button', { name: 'Close arm' }).click();
  await page.mouse.move(...(await middle(page, 'Walk backward')));
  await page.mouse.down();
  await expect(page.locator('.vnote')).toContainText('No rear view');
  await page.mouse.up();
  await page.mouse.move(1, 1);
  await expect(page.locator('.vnote')).toHaveCount(0);
}); // prettier-ignore

for (const [width, height, hasTouch] of [[1440, 900, false], [1366, 768, false], [844, 390, true], [390, 844, true], [390, 664, true]] as const)
  test.describe(`at ${width} x ${height}`, () => {
    test.use({ hasTouch, viewport: { width, height } });
    test('everything at the bottom is one row of signs, each with a name and a tip', async ({ page, open }) => {
      await open('/', 'standing', { controls: 'joysticks' });
      await keepStanding(page);
      const tools = page.locator('.tools button').filter({ visible: true });
      const narrow = width < 400; // there body and arm stand behind the three dots
      await expect(tools).toHaveCount(narrow ? 6 : 8);
      const boxes = await tools.evaluateAll((all) => all.map((e) => e.getBoundingClientRect().toJSON() as DOMRect));
      expect(new Set(boxes.map((b) => Math.round(b.y))).size).toBe(1);
      for (const b of boxes) expect([b.width, b.height]).toEqual(hasTouch ? [44, 44] : [36, 36]);
      expect(await page.locator('.dash .group').filter({ visible: true }).count()).toBe(0);
      for (const name of ['Lie down', 'Open gripper', 'Pick up from the floor', 'Take photo', 'Record video', ...(narrow ? [] : ['Body', 'Arm and gripper']), 'More'])
        await expect(page.locator('.tools').getByRole('button', { name, exact: true })).toHaveAttribute('data-tip', name);
      // the tip comes with the keyboard, too
      const tip = () => page.locator('.tools [data-tip="Take photo"]').evaluate((e) => getComputedStyle(e, '::after').display);
      expect(await tip()).toBe('none');
      await page.locator('.tools [data-tip="Take photo"]').focus();
      await page.keyboard.press('Shift');
      expect(await tip()).toBe('block');
    });
  }); // prettier-ignore

test('behind the three dots: how long a video becomes, and this computer keeps it', async ({ page, open, server }) => {
  await open('/', 'lying');
  await press(page, 'More');
  const lengths = page.getByRole('group', { name: 'Video length' });
  await expect(lengths.getByRole('button', { name: 'Until stopped' })).toHaveAttribute('aria-pressed', 'true');
  await lengths.getByRole('button', { name: '1 min' }).click();
  await page.reload();
  await press(page, 'More');
  await expect(lengths.getByRole('button', { name: '1 min' })).toHaveAttribute('aria-pressed', 'true');
  await page.keyboard.press('Escape');
  await press(page, 'Record video');
  await expect.poll(() => server.video?.longest).toBe(60);
  await pass(61_000);
  await expect(page.getByRole('button', { name: 'Record video' })).toBeVisible(); // it has ended by itself
});
