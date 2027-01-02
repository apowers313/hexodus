// The joysticks, and picking up the loose block of the simulated home, which has weight and slips.
import { expect, type Page } from '@playwright/test';
import type { Point } from '../browser/setup.ts';
import type { LiveOut } from '../src/contract/live.out.ts';
import { atRobot, button, goTo, lie, notes, stand, state, test } from './hands.ts';

/** What the robot was told last, joint by joint. */
function told(page: Page): () => Record<string, number> {
  let names: string[] = [];
  let at: Record<string, number> = {};
  page.on('websocket', (socket) => {
    socket.on('framereceived', ({ payload }) => {
      if (typeof payload !== 'string') return;
      const message = JSON.parse(payload) as LiveOut;
      if (message.t === 'hello') names = message.joints;
      else if (message.t === 'state') at = Object.fromEntries(names.map((n, i) => [n, message.commanded[i] ?? NaN]));
    });
  });
  return () => at;
}
async function joysticks(page: Page) {
  await page.evaluate(() => {
    localStorage.setItem('controls', 'joysticks');
    // nobody looks at the drawing of the robot here, and without a graphics card it takes much of the computer
    localStorage.setItem('panel robot', '{"open":false}');
  });
  await page.reload();
  await goTo(page, 'Home');
  await stand(page);
  await expect(page.locator('.cam img')).toBeVisible();
}
/** Pushes this joystick so far, each -1 to 1 to the right and up, and keeps it there. */
async function push(page: Page, stick: string, right: number, up: number) {
  const ring = await page.locator(`[data-stick=${stick}] .ring`).boundingBox();
  if (!ring) throw new Error(`no joystick ${stick}`);
  const [x, y] = [ring.x + ring.width / 2, ring.y + ring.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + (right * ring.width) / 2, y - (up * ring.height) / 2, { steps: 4 });
}
/** The same, until this is what the robot does. A note says why it does not, and ends the test. */
async function pushes(page: Page, stick: string, right: number, up: number, goes: () => unknown) {
  const { length } = await notes(page);
  await push(page, stick, right, up);
  await expect
    .poll(async () => !!(await goes()) || (await notes(page)).length > length, `${stick} ${right} ${up}`)
    .toBe(true);
  expect((await notes(page)).slice(length)).toEqual([]);
}
const walks = (page: Page, stick: string, right: number, up: number, says: string) =>
  pushes(page, stick, right, up, () => state(page).filter({ hasText: says }).count());
type Where = 'front' | 'middle' | 'back';
/**
 * What is green in the camera picture, in the window: its middle, or as near to its lower or upper edge as a finger gets.
 * Undefined while the block is not in the picture.
 */
const block = (page: Page, where: Where = 'middle') =>
  page.locator('.cam img').evaluate((img: HTMLImageElement, where): Point | undefined => {
    const [w, h] = [img.naturalWidth, img.naturalHeight];
    const paper = new OffscreenCanvas(w, h).getContext('2d');
    if (!paper || !w) return undefined;
    paper.drawImage(img, 0, 0);
    const { data } = paper.getImageData(0, 0, w, h);
    const green: [number, number][] = [];
    for (let i = 0; i < w * h; i++) {
      const [r = 0, g = 0, b = 0] = data.subarray(4 * i);
      if (g > 1.6 * r && g > 1.3 * b && g > 40) green.push([i % w, Math.floor(i / w)]);
    }
    if (green.length < (w * h) / 400) return undefined;
    const mean = (k: 0 | 1, of: [number, number][]) => of.reduce((sum, p) => sum + p[k], 0) / of.length;
    const [top, foot] = [green[0]?.[1] ?? 0, green.at(-1)?.[1] ?? 0];
    const y = where === 'middle' ? mean(1, green) : Math.round(where === 'front' ? foot - (foot - top) * 0.1 : top + (foot - top) * 0.1);
    const x = mean(0, where === 'middle' ? green : green.filter((p) => p[1] === y));
    const box = img.getBoundingClientRect();
    const k = Math.min(box.width / w, box.height / h);
    return [box.x + (box.width - w * k) / 2 + x * k, box.y + (box.height - h * k) / 2 + y * k];
  }, where); // prettier-ignore

test('each joystick moves its own part, and nothing moves when it is let go', async ({ page }) => {
  const at = told(page);
  await joysticks(page);
  for (const [stick, right, up, says] of [
    ['walk', 0, 0.9, 'Walking forward'],
    ['walk', 0.9, 0, 'Stepping right'],
    ['turn', -0.9, 0, 'Turning left'],
  ] as const) {
    await walks(page, stick, right, up, says);
    await page.mouse.up();
    await expect(state(page)).toHaveText('Standing');
  }
  for (const [stick, right, up, joint] of [
    ['turn', 0, 0.9, 'lf_upper'],
    ['reach', -0.9, 0, 'limb_yaw'],
    ['reach', 0, 0.9, 'limb_wrist'],
    ['lift', 0, 0.9, 'limb_shoulder'],
    ['lift', 0.9, 0, 'limb_elbow'],
  ] as const) {
    const before = at()[joint] ?? NaN;
    await pushes(page, stick, right, up, () => Math.abs((at()[joint] ?? NaN) - before) > 0.05);
    await page.mouse.up();
    await expect(state(page)).toHaveText('Standing');
  }
  await lie(page);
});

const grab = (page: Page) => page.locator('.grab');
/** Holds the one button, which offers this, until the page says how that ended. */
async function holds(page: Page, offers: string, ends: RegExp) {
  await expect(grab(page)).toHaveText(new RegExp(`^${offers}`));
  await expect(page.locator('.toast')).toHaveCount(0);
  const { length } = await notes(page);
  const box = await grab(page).boundingBox();
  if (!box) throw new Error('no button to hold');
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await expect.poll(async () => (await notes(page)).length).toBeGreaterThan(length);
  await page.mouse.up();
  expect((await notes(page))[length]).toMatch(ends);
}
/** Takes the block that is in the picture: steps closer first where the hand does not reach it. */
async function takes(page: Page, where: Where) {
  const press = async () => {
    await expect.poll(async () => !!(await block(page, where))).toBe(true);
    await page.mouse.click(...((await block(page, where)) ?? [NaN, NaN]));
    await expect(page.locator('.markbead, [data-path=mark] circle').first()).toBeVisible(); // bars, or a ring where it is too far
    await expect(grab(page)).toHaveText(/^Hold to (grab|step closer)/);
  };
  await press();
  if ((await grab(page).textContent())?.startsWith('Hold to step closer')) {
    await holds(page, 'Hold to step closer', /^Check the mark/);
    await press();
  }
  await holds(page, 'Hold to grab', /^Holding/);
  await expect(page.locator('.tools').getByRole('button', { name: 'Holding' })).toBeVisible();
}

const views = (page: Page) => ({
  looks: async (asks: RegExp) => {
    await button(page, 'Pick up from the floor').click();
    await expect(grab(page)).toHaveText(asks);
  },
  leaves: async () => {
    await button(page, 'Look ahead again').click();
    await expect(grab(page)).toHaveCount(0);
    await expect(page.locator('.going')).toHaveCount(0);
  },
});
/** A place on the floor in the middle of the picture, and the button held until the block lies there. */
async function puts(page: Page) {
  const cam = await page.locator('.cam img').boundingBox();
  if (!cam) throw new Error('no picture');
  await page.mouse.click(cam.x + cam.width / 2, cam.y + cam.height * 0.7);
  await holds(page, 'Hold to put down', /^(Gripper opened|Touched something)/);
}

test('from standing: sees the block, takes it wherever it is pressed, and puts it down', async ({ page }) => {
  await joysticks(page);
  const { looks, leaves } = views(page);
  // nobody has walked or led the hand: the block is in the picture as soon as the camera looks down
  await looks(/^Press on the thing/);
  for (const where of ['front', 'middle', 'back'] as const) {
    await takes(page, where);
    await leaves();
    await expect(page.locator('.tools').getByRole('button', { name: 'Holding' })).toBeVisible(); // it is still in the jaws
    await looks(/^Press where it goes/);
    await puts(page);
    await leaves();
    if (where !== 'back') await looks(/^Press on the thing/);
  }
  await lie(page);
});

for (const times of [1, 2])
  test(`takes and puts down with an arm that sags ${times === 1 ? '' : 'twice '}as far as one was measured to do`, async ({ page }) => {
    await joysticks(page);
    const { looks, leaves } = views(page);
    for (const [joint, by] of [['limb_shoulder', 0.02], ['limb_elbow', 0.038], ['limb_wrist', 0.02]] as const)
      await atRobot(`sag ${joint} ${-by * times}`);
    await looks(/^Press on the thing/);
    await takes(page, 'middle');
    await leaves();
    await looks(/^Press where it goes/);
    await puts(page);
    await leaves();
    await lie(page);
  }); // prettier-ignore
