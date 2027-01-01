// The model of the robot in three dimensions on Home, and the screen Servos that is built round it.
import type { Page } from '@playwright/test';
import type { FakeRobot } from '../fake/robot.ts';
import { firstEye, modelOf, partAt, seenAt } from '../src/robot/model.ts';
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, keepStanding, test } from './setup.ts';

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
  await expect(async () => {
    const now = await page.locator('canvas').evaluate((c: HTMLCanvasElement) => c.toDataURL());
    const same = now === last;
    last = now;
    expect(same).toBe(true);
  }).toPass();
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
  // the nearest to its middle. Few places: the robot of the test waits meanwhile
  const steps = Array.from({ length: 21 }, (_, i) => (i - 10) / 100).sort((a, b) => Math.abs(a) - Math.abs(b));
  const near = steps.flatMap((x) => steps.map((y) => [middle[0] + x, middle[1] + y] as const));
  const seen = near.filter((at) => [-0.01, 0, 0.01].every((d) => partAt(model, eye, wide, [at[0] + d, at[1] + d])?.servo === servo));
  const [x, y] = seen[0] ?? [9, 9];
  return [box.x + (box.width * (1 + x)) / 2, box.y + (box.height * (1 - y)) / 2];
} // prettier-ignore

test.describe('with WebGL', () => {
  test.beforeEach(async ({ page }) => {
    const there = await page.evaluate(() => document.createElement('canvas').getContext('webgl2') !== null);
    test.skip(!there, 'NOT CHECKED: this browser has no WebGL here. Firefox needs a display: xvfb-run');
    await count(page);
  });

  test('it is fetched only when somebody opens it, and leaves Stop and the bar alone', async ({ page, open }) => {
    const files: string[] = [];
    page.on('request', (r) => files.push(r.url()));
    await open('/', 'lying');
    await expect(page.getByRole('group', { name: 'The robot from above' })).toBeVisible();
    expect(files.filter((f) => f.includes('/assets/model'))).toEqual([]);
    await press(page, 'Model');
    await expect(canvas(page)).toBeVisible();
    expect(files.filter((f) => f.includes('/assets/model'))).toHaveLength(1);
    await expect.poll(() => draws(page)).toBeGreaterThan(0);
    for (const [width, height] of [[1440, 856], [1024, 724], [1280, 720], [360, 256]] as const) {
      await page.setViewportSize({ width, height });
      await picture(page);
      expect.soft(await page.evaluate(faultsOfLayout, { zoomed: width === 360, signIn: false }), `at ${width}`).toEqual([]);
    }
  }); // prettier-ignore

  for (const [width, height] of [[1366, 640], [1280, 600], [1024, 724], [1920, 1000]] as const)
    test(`its controls are one row in sight at ${width} x ${height}, under a banner too`, async ({ page, open }) => {
      await page.setViewportSize({ width, height });
      for (const state of ['lying', 'standing']) { // the second with "Lying down in", and a card of two lines
        await open('/', state);
        await press(page, 'Model');
        await expect(canvas(page)).toBeVisible();
        const buttons = page.getByRole('group', { name: 'View of the model' }).getByRole('button');
        for (const button of await buttons.all()) await expect(button).toBeInViewport({ ratio: 1 });
        expect(new Set(await buttons.evaluateAll((all) => all.map((b) => b.getBoundingClientRect().top))).size).toBe(1);
        expect((await canvas(page).boundingBox())?.height).toBeGreaterThan(159);
      }
    }); // prettier-ignore

  test('buttons, mouse and wheel turn and enlarge it, and First view goes back', async ({ page, open }) => {
    await open('/', 'lying');
    await press(page, 'Model');
    const first = await picture(page);
    const seen = new Set([first]);
    const other = async () => {
      const now = await picture(page);
      expect(seen.has(now)).toBe(false);
      seen.add(now);
    };
    for (const name of ['Rotate', 'From above', 'From the side', 'Zoom in']) {
      await page.getByRole('button', { name }).focus();
      await page.keyboard.press('Enter');
      await other();
    }
    const box = await canvas(page).boundingBox();
    if (!box) throw new Error();
    await page.mouse.move(box.x + 200, box.y + 100);
    await page.mouse.down();
    await page.mouse.move(box.x + 300, box.y + 130, { steps: 4 });
    await page.mouse.up();
    await other();
    await page.mouse.wheel(0, 300);
    await other();
    expect(new URL(page.url()).pathname).toBe('/'); // turning is no click on what is under the mouse
    await press(page, 'First view');
    await page.mouse.move(0, 0);
    expect(await picture(page)).toBe(first);
  });

  test('a click on a leg or on the arm opens it', async ({ page, open, server }) => {
    const { robot } = server;
    for (const [servo, name, heading] of [
      ['lf_lower', 'Servo 1, left front knee', 'Left front knee'],
      ['limb_elbow', 'Servo 21, elbow', 'Elbow'],
    ] as const) {
      await open('/', 'lying');
      await press(page, 'Model');
      await picture(page);
      await page.mouse.move(...(await spot(page, robot, servo)));
      await expect(canvas(page)).toHaveAttribute('title', name);
      await expect(page.locator('.parts .lit')).toContainText(servo.startsWith('limb') ? 'Arm' : 'Legs');
      await page.mouse.down();
      await page.mouse.up();
      await expect(page.getByRole('heading', { name: heading })).toBeVisible();
    }
  });

  test('it follows the robot, and draws nothing while nothing moves', async ({ page, open, server }) => {
    const { robot } = server;
    let states = 0;
    page.on('websocket', (s) => s.on('framereceived', ({ payload }) => (states += Number(String(payload).includes('"state"')))));
    await open('/', 'lying');
    await press(page, 'Model');
    const before = await picture(page);
    await page.mouse.move(0, 0);
    const [drawn, heard] = [await draws(page), states];
    await expect.poll(() => states).toBeGreaterThan(heard + 20);
    expect(await draws(page)).toBe(drawn);
    robot.measured[robot.index('limb_yaw')] = 1;
    await expect.poll(() => draws(page)).toBeGreaterThan(drawn);
    expect(await picture(page)).not.toBe(before);
  }); // prettier-ignore

  test('it says what is only ordered, what is left out, and that there is no data', async ({ page, open, server }) => {
    const { robot } = server;
    await open('/', 'standing');
    await keepStanding(page);
    await press(page, 'Model');
    const box = page.locator('.modelbox');
    await expect(canvas(page)).toBeVisible();
    await expect(box).not.toContainText('Striped');
    robot.unread.add('lf_upper');
    await expect(box).toContainText('Striped parts are only ordered to be there, not measured: Servo 3, left front upper leg');
    robot.silent.add('limb_elbow');
    await expect(box).toContainText("Left out, because the angle isn't known: Servo 21, elbow");
    const without = await picture(page);
    robot.silent.delete('limb_elbow');
    await expect(box).not.toContainText('Left out');
    expect(await picture(page)).not.toBe(without); // drawn again
    // the last pose is no longer true when nothing arrives any more
    server.dark = true;
    server.cut();
    await expect(box).toContainText('No data');
    await expect(canvas(page)).toBeHidden();
  }); // prettier-ignore

  test('keys and Stop work as without it', async ({ page, open, server }) => {
    const { robot } = server;
    await open('/', 'standing');
    await keepStanding(page);
    await press(page, 'Model');
    await expect.poll(() => draws(page)).toBeGreaterThan(0);
    await page.getByRole('button', { name: 'Rotate' }).focus();
    const label = page.locator('.modelview .ahead');
    const place = await label.getAttribute('style');
    for (const key of ['ArrowLeft', 'ArrowUp', '+', '-']) await page.keyboard.press(key);
    await page.keyboard.press('w');
    await expect(page.locator('body')).toContainText('Drive'); // what W says on every screen without driving buttons
    expect(await label.getAttribute('style')).toBe(place);
    expect(robot.status).not.toBe('moving');
    await page.keyboard.press('Escape');
    await expect.poll(() => robot.status).toBe('stopped');
  });

  test('opened thirty times it leaves nothing behind', async ({ page, open }) => {
    await open('/', 'lying');
    const contexts = () =>
      page.evaluate(() => {
        const all = (window as unknown as { seen: { contexts: WebGL2RenderingContext[] } }).seen.contexts;
        return [all.length, all.filter((c) => !c.isContextLost()).length];
      });
    for (let n = 1; n <= 30; n++) {
      const before = await draws(page);
      await press(page, 'Model');
      await expect.poll(() => draws(page)).toBeGreaterThan(before);
      await press(page, 'Parts');
      await expect(canvas(page)).toHaveCount(0);
    }
    expect(await contexts()).toEqual([1, 1]); // one is kept for the next time
    await expect(page.locator('canvas')).toHaveCount(0);
  });
});

for (const [why, says, first] of [
  ['the browser has no WebGL', "This browser can't show the model.", (page: Page) => page.addInitScript(() => {
    HTMLCanvasElement.prototype.getContext = () => null;
  })],
  ['the file does not arrive', "The model couldn't be loaded.", (page: Page) => page.route('**/assets/model*', (r) => r.abort())],
] as const)
  test(`the drawing stands in when ${why}`, async ({ page, open }) => {
    await first(page);
    await open('/', 'lying');
    await press(page, 'Model');
    await expect(page.getByText(says)).toBeVisible();
    await page.getByRole('button', { name: 'Servo 1, left front knee' }).click();
    await expect(page.getByRole('heading', { name: 'Left front knee' })).toBeVisible();
  }); // prettier-ignore

// ---------------------------------------------------------------- Servos

const cells = (page: Page) => page.locator('.grid td button');
const warms = (joint: { title: string }) => new RegExp(`^${joint.title}, \\d+ C$`);
for (const [width, height] of [[1440, 900], [844, 390], [390, 844]] as const)
  test.describe(`Servos under a finger at ${width} x ${height}`, () => {
    test.use({ hasTouch: true, viewport: { width, height } });
    test('each of the 24 is chosen by a tap, and nothing lies over the robot', async ({ page, open, server }) => {
      const { joints } = server.robot.info;
      await open('/servos', 'lying');
      await expect(cells(page)).toHaveCount(24);
      for (const joint of joints) {
        const cell = page.getByRole('button', { name: warms(joint) });
        if (width < 1000) expect((await cell.boundingBox())?.height).toBeGreaterThan(43.5);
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
  test(`Servos squeezes no box at ${width} x ${height}`, async ({ page, open }) => {
    await page.setViewportSize({ width, height });
    await open('/servos/limb_yaw', 'warm');
    await expect(page.locator('.movers')).toBeVisible();
    const squeezed = await page.locator('.side24 > *').evaluateAll((all) => all.filter((e) => e.scrollHeight > e.clientHeight + 1).length); // prettier-ignore
    expect(squeezed).toBe(0);
    await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]); // once the robot is drawn
  });

test('the tables of Servos show temperature, angle, voltage or timeouts, with the unit in the head', async ({ page, open, server }) => {
  const { robot } = server;
  robot.temperature[robot.index('rr_hip')] = null;
  await open('/servos', 'lying');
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
  await open('/servos/lf_lower', 'standing');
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
  await expect(async () => {
    await dialog.getByRole('button', { name: 'Turn off motors' }).click(); // not in the first half second
    await expect(dialog).toHaveCount(0, { timeout: 500 });
  }).toPass();
  await expect.poll(() => robot.info.joints.filter((_, i) => !robot.holding[i]).map((j) => j.name)).toEqual(robot.info.legs[0]?.joints); // prettier-ignore
});

test('Servos tells what it can without the model', async ({ page, open }) => {
  await page.route('**/assets/model*', (r) => r.abort());
  await open('/servos', 'lying');
  await expect(page.getByText("The model couldn't be loaded.")).toBeVisible();
  await cells(page).first().click();
  await expect(page.getByRole('heading', { name: 'Left front hip' })).toBeVisible();
});

test.describe('the model on Servos', () => {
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
    await open('/servos', 'lying');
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
    await expect(page).toHaveURL(/\/servos\/lf_lower$/);
    await expect(page.getByRole('heading', { name: 'Left front knee' })).toBeVisible();
  });
  test('it draws nothing while no servo moves or warms', async ({ page, open }) => {
    let states = 0;
    page.on('websocket', (s) => s.on('framereceived', ({ payload }) => (states += Number(String(payload).includes('"state"'))))); // prettier-ignore
    await open('/servos', 'lying');
    await picture(page);
    const frames = 20;
    await expect(async () => {
      const [drawn, heard] = [await draws(page), states];
      await expect.poll(() => states).toBeGreaterThan(heard + frames);
      expect(await draws(page)).toBe(drawn);
    }).toPass();
  });
  test('the handle leads the hand, letting go stops it, and a stopped robot says why it does not follow', async ({ page, open, server }) => {
    const { robot } = server;
    await open('/servos', 'standing');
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
  test('Esc stops while the hand is led', async ({ page, open, server }) => {
    const { robot } = server;
    await open('/servos', 'standing');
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
