// The model of the robot in three dimensions in its panel on Home, and the screen Robot that is built round it.
import type { Page } from '@playwright/test';
import type { FakeRobot } from '../fake/robot.ts';
import { firstEye, modelOf, partAt, seenAt } from '../src/robot/model.ts';
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, glass, keepStanding, pass, test } from './setup.ts';

/** Counts in the page what reaches the graphics system, and every canvas that was given to it. */
const count = (page: Page) =>
  page.addInitScript(() => {
    const seen = { draws: 0, contexts: [] as WebGL2RenderingContext[] };
    Object.assign(window, { seen });
    const { drawElements } = WebGL2RenderingContext.prototype as {
      drawElements: (this: WebGL2RenderingContext, ...args: Parameters<WebGL2RenderingContext['drawElements']>) => void;
    };
    WebGL2RenderingContext.prototype.drawElements = function (...args) {
      seen.draws += 1;
      if (!seen.contexts.includes(this)) seen.contexts.push(this);
      drawElements.apply(this, args);
    };
    // so that a test can read the picture at any time
    const { getContext } = HTMLCanvasElement.prototype as { getContext: (...args: unknown[]) => unknown };
    HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, kind: string, how?: object) {
      return getContext.call(this, kind, { ...how, preserveDrawingBuffer: true });
    } as typeof HTMLCanvasElement.prototype.getContext;
  });
const draws = (page: Page) => page.evaluate(() => (window as unknown as { seen: { draws: number } }).seen.draws);
const canvas = (page: Page) => page.getByRole('img', { name: 'Robot model' });
const press = (page: Page, name: string) => page.getByRole('button', { name, exact: true }).click();
/** The picture itself. It stands still when two in a row are the same. */
async function picture(page: Page): Promise<string> {
  let last = '';
  const stands = async () => {
    const now = await page.locator('canvas').evaluate((c: HTMLCanvasElement) => c.toDataURL());
    const same = now === last;
    last = now;
    return same;
  };
  await expect.poll(stands).toBe(true);
  return last;
}
/** A place where the page draws a servo in its first view, not covered by another part. */
async function spot(page: Page, robot: FakeRobot, servo: string): Promise<[number, number]> {
  const box = await canvas(page).boundingBox();
  const model = modelOf(robot.info, robot.looks, robot.state());
  if (!box || !model) throw new Error('nothing is drawn');
  const wide = box.width / box.height;
  const eye = firstEye(model, wide);
  const part = model.parts.find((p) => p.servo === servo);
  const middle = part && seenAt(eye, wide, part.at);
  if (!middle) throw new Error(`${servo} is not drawn`);
  // the nearest to its middle. Few places, for speed
  const steps = Array.from({ length: 21 }, (_, i) => (i - 10) / 100).sort((a, b) => Math.abs(a) - Math.abs(b));
  const near = steps.flatMap((x) => steps.map((y) => [middle[0] + x, middle[1] + y] as const));
  const seen = near.filter((at) => [-0.01, 0, 0.01].every((d) => partAt(model, eye, wide, [at[0] + d, at[1] + d])?.servo === servo));
  const [x, y] = seen[0] ?? [9, 9];
  return [box.x + (box.width * (1 + x)) / 2, box.y + (box.height * (1 - y)) / 2];
} // prettier-ignore

test.describe('with WebGL', () => {
  test.beforeEach(async ({ page, server }) => {
    // Pictures are compared here. The joints of an arm or a leg add up, and stay below what the page draws anew:
    // 0.005 radians and 1 mm (looksOther in src/robot/model.ts).
    server.robot.trembles = 0.001;
    const there = await page.evaluate(() => document.createElement('canvas').getContext('webgl2') !== null);
    test.skip(!there, 'NOT CHECKED: this browser has no WebGL here. Firefox needs a display: xvfb-run');
    await count(page);
  });

  test('it follows the robot, and draws nothing while nothing moves', async ({ page, open, server }) => {
    const { robot } = server;
    let states = 0;
    page.on('websocket', (s) => s.on('framereceived', ({ payload }) => (states += Number(String(payload).includes('"state"')))));
    await open('/', 'lying');
    const before = await picture(page);
    await page.mouse.move(0, 0);
    const [drawn, heard] = [await draws(page), states];
    await expect.poll(() => states).toBeGreaterThan(heard + 20);
    expect(await draws(page)).toBe(drawn);
    robot.measured[robot.index('limb_yaw')] = 1;
    await expect.poll(() => draws(page)).toBeGreaterThan(drawn);
    await expect.poll(() => picture(page)).not.toBe(before);
  }); // prettier-ignore

  test('on Home a drag turns it, and the view goes back by itself after 10 s or at once after a double press', async ({ page, open, server }) => {
    await open('/', 'standing', { controls: 'joysticks' });
    await keepStanding(page);
    const first = await picture(page);
    const box = await canvas(page).boundingBox();
    if (!box) throw new Error('no picture');
    const [x, y] = [box.x + box.width / 2, box.y + box.height - 20];
    await page.mouse.move(x, y);
    await page.mouse.wheel(0, 300);
    expect(await picture(page)).toBe(first);
    const turn = async () => {
      await page.mouse.move(x, y);
      await page.mouse.down();
      // Firefox keeps the last moves back until it draws again, or until the button goes up
      const there = await page.evaluateHandle(
        (to) => ({
          come: new Promise<void>((done) => {
            const on = (e: PointerEvent) => {
              if (e.clientX >= to) done();
            };
            addEventListener('pointermove', on, true);
          }),
        }),
        Math.floor(x + 60),
      );
      await page.mouse.move(x + 60, y - 30, { steps: 5 });
      await there.evaluate(({ come }) => come);
    };
    await turn();
    await pass(15_000); // held: it stays
    const aside = await picture(page);
    expect(aside).not.toBe(first);
    await page.mouse.up();
    await pass(8000);
    expect(await picture(page)).toBe(aside);
    await pass(3000);
    expect(await picture(page)).toBe(first);
    await turn();
    await page.mouse.up();
    expect(await picture(page)).not.toBe(first);
    await page.mouse.dblclick(x, y);
    await pass(1000);
    expect(await picture(page)).toBe(first);
    expect(server.robot.status).toBe('ready'); // and the robot itself has not moved
    expect(server.robot.stand).toMatchObject({ x: 0, y: 0 });
  }); // prettier-ignore
  test('on Home one finger turns it, and a second one enlarges nothing', async ({ page, open, browserName }) => {
    test.skip(browserName !== 'chromium', 'only Chromium lets a test use two fingers');
    await open('/', 'lying');
    const first = await picture(page);
    const box = await canvas(page).boundingBox();
    if (!box) throw new Error('no picture');
    const [x, y] = [box.x + box.width / 2, box.y + box.height - 20];
    const fingers = await glass(page);
    await fingers.down(0, [x - 20, y]);
    await fingers.down(1, [x + 20, y]);
    await fingers.move(1, [x + 90, y]);
    expect(await picture(page)).toBe(first);
    await fingers.lift(1);
    await fingers.move(0, [x - 80, y]);
    await fingers.lift(0);
    expect(await picture(page)).not.toBe(first);
  });
  test('on Home it fits the robot again after the arm has reached out of it', async ({ page, open, server }) => {
    const { robot } = server;
    await open('/', 'lying');
    const first = await picture(page);
    const arm = robot.info.joints.flatMap((j, i) => (j.direct ? [i] : []));
    const folded = arm.map((i) => robot.measured[i] ?? 0);
    for (const i of arm) robot.measured[i] = 0;
    await expect.poll(() => picture(page)).not.toBe(first);
    arm.forEach((i, k) => (robot.measured[i] = folded[k] ?? 0));
    await expect.poll(() => picture(page)).toBe(first);
  });
  test('opened thirty times it leaves nothing behind', async ({ page, open }) => {
    await open('/', 'lying');
    const contexts = () =>
      page.evaluate(() => {
        const all = (window as unknown as { seen: { contexts: WebGL2RenderingContext[] } }).seen.contexts;
        return [all.length, all.filter((c) => !c.isContextLost()).length];
      });
    for (let n = 1; n <= 30; n++) {
      const before = n > 1 ? await draws(page) : 0;
      if (n > 1) await press(page, 'Show robot model');
      await expect.poll(() => draws(page)).toBeGreaterThan(before);
      await press(page, 'Close robot model');
      await expect(canvas(page)).toHaveCount(0);
    }
    expect(await contexts()).toEqual([1, 1]); // one is kept for the next time
    await expect(page.locator('canvas')).toHaveCount(0);
  });
});

for (const [why, says, first] of [
  ['the browser has no WebGL', "This browser can't display the 3D model.", (page: Page) => page.addInitScript(() => {
    HTMLCanvasElement.prototype.getContext = () => null;
  })],
  ['the file does not arrive', "Couldn't load the model.", (page: Page) => page.route('**/assets/model*', (r) => r.abort())],
] as const)
  test(`the panel says so when ${why}`, async ({ page, open }) => {
    await first(page);
    await open('/', 'lying');
    await expect(page.getByRole('region', { name: 'Robot model' })).toContainText(says);
  }); // prettier-ignore

// ---------------------------------------------------------------- Robot

const cells = (page: Page) => page.locator('.grid td button');
const warms = (joint: { title: string }) => new RegExp(`^${joint.title}, \\d+ C$`);
for (const [width, height] of [[1440, 900], [844, 390], [390, 844]] as const)
  test.describe(`Robot under a finger at ${width} x ${height}`, () => {
    test.use({ hasTouch: true, viewport: { width, height } });
    test('each of the 24 is chosen by a tap, and nothing lies over the robot', async ({ page, open, server }) => {
      const { joints } = server.robot.info;
      await open('/robot', 'lying');
      await expect(cells(page)).toHaveCount(24);
      for (const joint of joints) {
        const cell = page.getByRole('button', { name: warms(joint) });
        if (width < 1000) expect((await cell.boundingBox())?.height).toBeGreaterThan(35);
        await cell.tap();
        await expect(page.getByRole('heading', { name: joint.title, exact: true })).toBeVisible();
        await expect(page.locator('.pair')).toContainText(`Servo number${joint.servo}`);
        await expect(cell).toHaveAttribute('aria-pressed', 'true');
      }
      const over = await page.evaluate(() => {
        const stage = document.querySelector('.stagebox')?.getBoundingClientRect();
        return [...document.querySelectorAll('main :is(button, .box > h2)')].filter((e) => {
          const r = e.getBoundingClientRect();
          return stage && r.width > 0 && r.left < stage.right - 1 && stage.left + 1 < r.right && r.top < stage.bottom - 1 && stage.top + 1 < r.bottom;
        }).length;
      });
      expect(over).toBe(0);
      const line = page.locator('.pickline');
      if (width > 760) return;
      // on a phone the chosen servo stands directly under the robot, and leads to its facts
      await line.scrollIntoViewIfNeeded();
      await expect(line).toContainText(/Gripper\s*\d+ C/);
      const [stage, under] = [await page.locator('.stagebox').boundingBox(), await line.boundingBox()];
      expect((under?.y ?? 0) - (stage?.y ?? 0) - (stage?.height ?? 0)).toBeLessThan(16);
      await line.tap();
      await expect(page.getByRole('heading', { name: 'Gripper' })).toBeInViewport();
    });
  }); // prettier-ignore

for (const [width, height] of [
  [1366, 650],
  [1024, 768],
] as const)
  test(`Robot squeezes no box at ${width} x ${height}`, async ({ page, open }) => {
    await page.setViewportSize({ width, height });
    await open('/robot/limb_yaw', 'warm');
    await expect(page.locator('.movers')).toBeVisible();
    const squeezed = await page.locator('.side24 > *').evaluateAll((all) => all.filter((e) => e.scrollHeight > e.clientHeight + 1).length); // prettier-ignore
    expect(squeezed).toBe(0);
    await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
  });

test('the tables of Robot show temperature, angle, voltage or timeouts, with the unit in the head', async ({ page, open, server }) => {
  const { robot } = server;
  robot.temperature[robot.index('rr_hip')] = null;
  await open('/robot', 'lying');
  await expect(page.getByRole('button', { name: 'Right rear hip, no data' })).toHaveText('?');
  for (const text of await cells(page).allInnerTexts()) expect(text).toMatch(/^(\d+|\?)$/);
  await expect(page.locator('.stops td')).toHaveText(['70', '70', '55', '55', '55', '55']);
  const show = page.getByRole('group', { name: 'Show' });
  for (const [name, unit, text] of [['Angle', 'Angle (deg)', /^-?\d+$/], ['Voltage', 'Voltage (V)', /^\d+\.\d$/], ['Timeouts', 'Timeouts', /^\d+$/]] as const) {
    await show.getByRole('button', { name }).click();
    await expect(page.locator('.side24 h2 small')).toHaveText([unit, unit]);
    for (const cell of await cells(page).all()) await expect(cell).toHaveText(text);
    await expect(page.locator('.stops')).toHaveCount(0);
  }
  await expect(page.getByRole('button', { name: 'Right middle knee, 12 timeouts' })).toBeVisible();
}); // prettier-ignore

test("a leg's motors are turned off only after a stop and a question", async ({ page, open, server }) => {
  const { robot } = server;
  await open('/robot/lf_lower', 'standing');
  await keepStanding(page);
  const off = page.getByRole('button', { name: "Turn off this leg's motors..." });
  await expect(off).toHaveAttribute('aria-disabled', 'true');
  await off.click({ force: true });
  await expect(page.locator('.toast')).toHaveText('Stop the robot first');
  await page.locator('#stop').click();
  await expect(off).not.toHaveAttribute('aria-disabled');
  await off.click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('Turn off left front leg motors?The leg goes limp. The robot may drop.');
  expect(robot.holding.every(Boolean)).toBe(true);
  const yes = dialog.getByRole('button', { name: 'Turn off motors' });
  await yes.click(); // not in the first half second
  await pass(600);
  expect(robot.holding.every(Boolean)).toBe(true);
  await yes.click();
  await expect(dialog).toHaveCount(0);
  await expect.poll(() => robot.info.joints.filter((_, i) => !robot.holding[i]).map((j) => j.name)).toEqual(robot.info.legs[0]?.joints); // prettier-ignore
});

test('Robot tells what it can without the model', async ({ page, open }) => {
  await page.route('**/assets/model*', (r) => r.abort());
  await open('/robot', 'lying');
  await expect(page.getByText("Couldn't load the model.")).toBeVisible();
  await cells(page).first().click();
  await expect(page.getByRole('heading', { name: 'Left front hip' })).toBeVisible();
});

test.describe('the model on Robot', () => {
  test.beforeEach(async ({ page }) => {
    const there = await page.evaluate(() => document.createElement('canvas').getContext('webgl2') !== null);
    test.skip(!there, 'NOT CHECKED: this browser has no WebGL here. Firefox needs a display: xvfb-run');
    await count(page);
  });
  const grip = (page: Page) => page.locator('.handgrip');
  const middle = async (page: Page): Promise<[number, number]> => {
    await expect(grip(page)).toBeVisible();
    await picture(page);
    const box = await grip(page).boundingBox();
    if (!box) throw new Error('no handle');
    return [box.x + box.width / 2, box.y + box.height / 2];
  };
  test('a press on a servo chooses it, and the view has its buttons', async ({ page, open, server }) => {
    await open('/robot', 'lying');
    const first = await picture(page);
    const seen = new Set([first]);
    for (const name of ['Zoom out', 'Top', 'Side', 'Zoom in']) {
      await press(page, name);
      const now = await picture(page);
      expect(seen.has(now), name).toBe(false);
      seen.add(now);
    }
    await press(page, 'Reset view');
    await page.mouse.move(0, 0);
    expect(await picture(page)).toBe(first);
    await press(page, 'About the model');
    await expect(page.getByRole('dialog')).toContainText('Drag the round handle to move the hand');
    await page.keyboard.press('Escape');
    await page.mouse.click(...(await spot(page, server.robot, 'lf_lower')));
    await expect(page).toHaveURL(/\/robot\/lf_lower$/);
    await expect(page.getByRole('heading', { name: 'Left front knee' })).toBeVisible();
    // on it again, or beside the robot, chooses none; a drag that begins there only turns the robot
    await page.mouse.click(...(await spot(page, server.robot, 'lf_lower')));
    await expect(page).toHaveURL(/\/robot$/);
    await page.mouse.click(...(await spot(page, server.robot, 'lf_lower')));
    await expect(page).toHaveURL(/\/robot\/lf_lower$/);
    const stage = await page.locator('.stagebox').boundingBox();
    const [x, y] = [(stage?.x ?? 0) + 6, (stage?.y ?? 0) + 6];
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 60, y, { steps: 4 });
    await page.mouse.up();
    await expect(page).toHaveURL(/\/robot\/lf_lower$/);
    await page.mouse.click(x, y);
    await expect(page).toHaveURL(/\/robot$/);
    await expect(page.locator('.detail24')).toHaveCount(0);
  });
  test('it draws nothing while no servo moves or warms', async ({ page, open }) => {
    let states = 0;
    page.on('websocket', (s) => s.on('framereceived', ({ payload }) => (states += Number(String(payload).includes('"state"'))))); // prettier-ignore
    await open('/robot', 'lying');
    await picture(page);
    const [drawn, heard] = [await draws(page), states];
    await expect.poll(() => states).toBeGreaterThan(heard + 20);
    expect(await draws(page)).toBe(drawn);
  });
  test('the handle leads the hand, letting go stops it, and a stopped robot says why it does not follow', async ({ page, open, server }) => {
    const { robot } = server;
    await open('/robot', 'standing');
    await keepStanding(page);
    const arm = () => robot.info.joints.flatMap((j, i) => (j.direct ? [robot.measured[i] ?? 0] : []));
    const away = (from: number[]) => Math.hypot(...arm().map((v, i) => v - (from[i] ?? 0)));
    const before = arm();
    const [x, y] = await middle(page);
    await page.mouse.move(x, y);
    await page.mouse.down();
    expect(away(before)).toBeLessThan(0.02); // a touch moves nothing
    await page.mouse.move(x + 30, y + 40, { steps: 6 });
    await expect.poll(() => away(before)).toBeGreaterThan(0.05);
    await page.mouse.up();
    await expect.poll(() => robot.status).toBe('ready');
    await page.keyboard.press('Escape');
    await expect.poll(() => robot.status).toBe('stopped');
    const still = arm();
    const [x2, y2] = await middle(page);
    await page.mouse.move(x2, y2);
    await page.mouse.down();
    await page.mouse.move(x2 + 20, y2 + 20, { steps: 3 });
    await expect(page.locator('.views [role=status]')).toContainText('Clear the stop first');
    await page.mouse.up();
    expect(away(still)).toBeLessThan(0.02);
  }); // prettier-ignore
  for (const path of ['/robot', '/'])
    test(`Esc stops while the hand is led on ${path}`, async ({ page, open, server }) => {
      const { robot } = server;
      await open(path, 'standing');
      await keepStanding(page);
      const [x, y] = await middle(page);
      await page.mouse.move(x, y);
      await page.mouse.down();
      await page.mouse.move(x + 30, y + 40, { steps: 6 });
      await expect.poll(() => robot.status).toBe('moving');
      await page.keyboard.press('Escape');
      await expect.poll(() => robot.status).toBe('stopped');
      await page.mouse.up();
    });
});
