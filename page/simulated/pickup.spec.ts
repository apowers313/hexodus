// The joysticks, and picking up the loose block of the simulated home, which has weight and slips.
import { expect, type Page } from '@playwright/test';
import { holdMouse, middle, type Point } from '../browser/setup.ts';
import type { LiveOut } from '../src/contract/live.out.ts';
import { button, goTo, lie, stand, state, test } from './hands.ts';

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
/** The middle of what is green in the camera picture, in the window; undefined while the block is not in it. */
const block = (page: Page) =>
  page.locator('.cam img').evaluate((img: HTMLImageElement): Point | undefined => {
    const [w, h] = [img.naturalWidth, img.naturalHeight];
    const paper = new OffscreenCanvas(w, h).getContext('2d');
    if (!paper || !w) return undefined;
    paper.drawImage(img, 0, 0);
    const { data } = paper.getImageData(0, 0, w, h);
    let [n, x, y] = [0, 0, 0];
    for (let i = 0; i < w * h; i++) {
      const [r = 0, g = 0, b = 0] = data.subarray(4 * i);
      if (g > 1.6 * r && g > 1.3 * b && g > 40) [n, x, y] = [n + 1, x + (i % w), y + Math.floor(i / w)];
    }
    if (n < (w * h) / 400) return undefined;
    const box = img.getBoundingClientRect();
    const k = Math.min(box.width / w, box.height / h);
    return [box.x + (box.width - w * k) / 2 + (x / n) * k, box.y + (box.height - h * k) / 2 + (y / n) * k];
  });

test('each joystick moves its own part, and nothing moves when it is let go', async ({ page }) => {
  const at = told(page);
  await joysticks(page);
  for (const [stick, right, up, says] of [
    ['walk', 0, 0.9, 'Walking forward'],
    ['walk', 0.9, 0, 'Stepping right'],
    ['turn', -0.9, 0, 'Turning left'],
  ] as const) {
    await push(page, stick, right, up);
    await expect(state(page)).toContainText(says);
    await page.mouse.up();
    await expect(state(page)).toHaveText('Standing');
  }
  for (const [stick, right, up, joint] of [
    ['turn', 0, 0.9, 'lf_upper'],
    ['reach', -0.9, 0, 'limb_yaw'],
    ['reach', 0, 0.9, 'limb_shoulder'],
    ['lift', 0, 0.9, 'limb_shoulder'],
    ['lift', 0.9, 0, 'limb_roll'],
  ] as const) {
    const before = at()[joint] ?? NaN;
    await push(page, stick, right, up);
    await expect.poll(() => Math.abs((at()[joint] ?? NaN) - before), `${stick} ${right} ${up}`).toBeGreaterThan(0.05);
    await page.mouse.up();
    await expect(state(page)).toHaveText('Standing');
  }
  await lie(page);
});

test('steps up to the block, takes it, carries it and puts it down', async ({ page }) => {
  await joysticks(page);
  await button(page, 'Pick up from the floor').click();
  const grab = page.locator('.grab');
  await expect(grab).toHaveText(/^Hold to grab/);
  await push(page, 'walk', 0, 0.5);
  await expect.poll(() => block(page).then((p) => p !== undefined)).toBe(true);
  await page.mouse.up();
  await expect(state(page)).toHaveText('Standing');
  const said = page.locator('.toast');
  const mark = async () => {
    const to = await block(page);
    if (!to) throw new Error('the block is out of sight');
    await page.mouse.click(...to);
    await expect(page.locator('.markbead')).toBeVisible();
    await expect(grab).toHaveText(/^Hold to (grab|step)/);
  };
  await mark();
  if ((await grab.textContent())?.startsWith('Hold to step')) {
    await holdMouse(page, 'Hold to step closer');
    await expect(grab).toHaveText(/^Let go/);
    await expect(grab).toHaveText(/^Hold to grab/);
    await page.mouse.up();
    await expect(state(page)).toHaveText('Standing');
    await mark();
  }
  await holdMouse(page, 'Hold to grab');
  await expect(said).toHaveText('Holding');
  await page.mouse.up();
  await expect(grab).toHaveText(/^Hold to put down/);
  await push(page, 'lift', 0, 0.9);
  await page.mouse.up();
  await expect(grab).toHaveText(/^Hold to put down/); // it holds while it is carried
  await page.mouse.click(...(await middle(page, 'Look ahead again')));
  await button(page, 'Pick up from the floor').click();
  await expect(grab).toHaveText(/^Hold to put down/);
  await holdMouse(page, 'Hold to put down');
  await expect(said).toHaveText(/^(Gripper opened|Touched something)/);
  await page.mouse.up();
  await lie(page);
});
