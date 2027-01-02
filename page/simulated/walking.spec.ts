// The page with the real guard, walking, web, lidar and camera program. Every test leaves the robot lying, without a stop.
import { expect, type Page } from '@playwright/test';
import { clearable, holdMouse, panelOf, plays } from '../browser/setup.ts';
import type { RobotInfo } from '../src/contract/http.ts';
import type { LiveOut } from '../src/contract/live.out.ts';
import { wifi } from './wifi.ts';
import { apart, atRobot, button, enter, goTo, lie, notes, PAGE_ADDRESS, presses, stand, state, test } from './hands.ts';

test('walks, and does not go on without camera or lidar', async ({ page }) => {
  await goTo(page, 'Home');
  await stand(page);
  await expect(page.locator('.cam img')).toBeVisible();
  await page.keyboard.down('w');
  await expect(state(page)).toContainText('Walking forward');
  await atRobot('fault camera-missing');
  await expect(state(page)).toHaveText('Standing');
  await page.keyboard.up('w');
  await atRobot('clear camera-missing');
  await expect(page.locator('.cam').getByText(/Video paused|No video/)).toHaveCount(0);

  const box = await page.locator('.lidarmap').boundingBox();
  if (!box) throw new Error();
  const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x - 40, y - 90, { steps: 4 });
  await expect(state(page)).toContainText('Walking');
  await atRobot('fault lidar-silent');
  await expect(state(page)).toHaveText('Standing');
  await page.mouse.up();
  await atRobot('clear lidar-silent');
  await lie(page);
});

test('walks by a joystick, faster the farther it is pushed', async ({ page }) => {
  const sent: number[] = [];
  page.on('websocket', (socket) => {
    socket.on('framesent', ({ payload }) => {
      const wish =
        typeof payload === 'string' ? (JSON.parse(payload) as { t: string; velocity?: number[] }) : undefined;
      if (wish?.t === 'wish' && wish.velocity) sent.push(wish.velocity[0] ?? 0);
    });
  });
  await page.reload();
  await goTo(page, 'Home');
  await stand(page);
  await button(page, 'More').click();
  await button(page, 'Joysticks').click();
  await expect(page.locator('.cam img')).toBeVisible();
  const ring = await page.locator('[data-stick=walk] .ring').boundingBox();
  if (!ring) throw new Error('no joystick');
  const [x, y] = [ring.x + ring.width / 2, ring.y + ring.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x, y - 25, { steps: 3 });
  await expect(state(page)).toContainText('Walking forward');
  const slow = sent.at(-1) ?? 0;
  await page.mouse.move(x, y - 60, { steps: 3 });
  await expect.poll(() => sent.at(-1)).toBeGreaterThan(1.5 * slow);
  expect(slow).toBeGreaterThan(0);
  await page.mouse.up();
  await expect(state(page)).toHaveText('Standing');
  await lie(page);
});

test('a short gap in the Wi-Fi, or in the browser, takes nothing away', async ({ page }) => {
  const air = await wifi(PAGE_ADDRESS);
  // A robot without a camera: with one, a walk also ends when pictures come late, and a slow computer makes them late.
  await page.route('**/api/v1/robot', async (route) => {
    const answer = await route.fetch();
    const info = (await answer.json()) as RobotInfo;
    await route.fulfill({
      response: answer,
      json: { ...info, sensors: info.sensors.filter(({ kinds }) => !kinds.includes('color')) },
    });
  });
  await page.goto(air.address); // the same computer at another port: it stays signed in
  await button(page, 'Continue').click();
  await goTo(page, 'Home');
  await stand(page);
  const rests = () => atRobot('until it rests');
  const offline = () => expect(state(page)).toHaveText('No connection');
  /** An open question of the browser stops the whole page, as a browser with much to do does. */
  const busy = async () => {
    page.once('dialog', (question) => void rests().then(() => question.accept()));
    await page.evaluate(() => {
      alert('');
    });
  };
  const walks = async () => {
    await page.keyboard.up('w');
    await expect(state(page)).toHaveText('Standing');
    return presses(page, () => page.keyboard.down('w'), /Walking forward/);
  };
  for (const happens of [() => air.gap(rests), () => air.gap(offline), busy]) {
    const before = await walks();
    await apart(happens, happens === busy);
    await expect(state(page)).toHaveText('Standing'); // with the key still down
    await expect.poll(async () => (await notes(page)).length).toBeGreaterThan(before);
    expect((await notes(page))[before]).toContain('Press again');
    const walk = button(page, 'Walk forward');
    await expect(walk.or(button(page, 'Take control')).first()).toBeVisible();
    expect(await walk.isVisible()).toBe(true); // it is still in control
    await walks();
    await page.keyboard.up('w');
    await expect(state(page)).toHaveText('Standing');
  }
  await lie(page);
  air.close();
});

test('time goes on when the browser counts wrongly what it has sent', async ({ page }) => {
  // Firefox does for ever, after a message and a ping of the robot have crossed
  await page.evaluate(() => {
    Object.defineProperty(WebSocket.prototype, 'bufferedAmount', { get: () => 50 });
  });
  const now = Number(await atRobot('round'));
  await expect.poll(async () => Number(await atRobot('round'))).toBeGreaterThan(now + 30);
});

test('Stop wins over clearing the stop before it', async ({ page }) => {
  await goTo(page, 'Home');
  await stand(page);
  await holdMouse(page, 'Turn left');
  await expect(state(page)).toContainText('Turning left');
  await page.keyboard.press('Escape');
  await page.mouse.up();
  await expect(state(page)).toHaveText('Stopped');
  await clearable(page);
  // both presses in one moment, so that the second one is on its way before the first is answered
  await page.evaluate(() => {
    const clear = [...document.querySelectorAll('button')].find((b) => b.textContent === 'Clear stop');
    clear?.click();
    document.querySelector<HTMLElement>('#stop')?.click();
  });
  await clearable(page); // a second after the newer stop, long after the answer to the older press
  expect(await notes(page)).toEqual([]);
  await expect(state(page)).toHaveText('Stopped');
  await page.locator('.msg').getByRole('button', { name: 'Clear stop' }).click();
  await expect(state(page)).toHaveText('Standing');
  await expect.poll(() => notes(page)).toEqual(['Stop cleared']);
  await lie(page);
});

test('a second computer learns who has control', async ({ page, browser }) => {
  await stand(page);
  const context = await browser.newContext();
  const second = await context.newPage();
  await enter(second);
  await expect(second.getByText(/^(Mac|\w+ PC)( \d+)? is in control\.$/)).toBeVisible();
  await button(second, 'Take control').click();
  await expect(page.getByText(/^(Mac|\w+ PC)( \d+)? is in control\.$/)).toBeVisible();
  await lie(second);
  await context.close();
});

test('takes a photo and records a video with the camera of the robot, and the video plays', async ({ page }) => {
  await page.goto(PAGE_ADDRESS);
  await button(page, 'Take photo').click();
  await expect(page.locator('.toast')).toHaveText('Photo saved');
  await goTo(page, 'Media');
  const picture = page.locator('.shot img');
  await expect.poll(() => picture.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(300);
  await goTo(page, 'Home');
  await button(page, 'Record video').click();
  await expect(button(page, /^Recording video, 0:0[5-9]$/)).toBeVisible();
  await button(page, 'Stop recording').click();
  await expect(button(page, 'Record video')).toBeVisible();
  await goTo(page, 'Media');
  await plays(page, 2);
  const video = page.locator('.shot video');
  expect(await video.evaluate((v: HTMLVideoElement) => v.videoWidth)).toBeGreaterThan(300);
  expect(await video.evaluate((v: HTMLVideoElement) => v.duration)).toBeGreaterThan(3);
});

/** The joint angles that the guard sends to the servos, with the robot's own clock. */
function follow(page: Page) {
  const seen: { now: number; at: Record<string, number> }[] = [];
  let names: string[] = [];
  page.on('websocket', (socket) => {
    socket.on('framereceived', ({ payload }) => {
      if (typeof payload !== 'string') return;
      const message = JSON.parse(payload) as LiveOut;
      if (message.t === 'hello') names = message.joints;
      else if (message.t === 'state')
        seen.push({
          now: message.now,
          at: Object.fromEntries(names.map((n, i) => [n, message.commanded[i] ?? NaN])),
        });
    });
  });
  return seen;
}

test('goes to every stored position, opens and closes the gripper, changes height and tilt', async ({ page }) => {
  await goTo(page, 'Home');
  await stand(page);
  await panelOf(page, 'Arm and gripper');
  const positions = page.locator('.dash [data-go^="go-"]');
  const going = page.locator('.going');
  for (let i = (await positions.count()) - 1; i >= 0; i--) {
    await positions.nth(i).click();
    await expect(positions.nth(i)).toHaveAttribute('aria-current', 'true');
    await expect(going).toHaveCount(0);
  }
  const arm = page.locator('.group[aria-label="Arm"] header');
  await page.keyboard.press('n');
  await expect(arm).toContainText(/(9\d|100)% open/);
  await expect(going).toHaveCount(0);
  await page.keyboard.press('m');
  await expect(arm).toContainText(/ \d% open/);
  await expect(going).toHaveCount(0);

  await panelOf(page, 'Body');
  const body = page.locator('.group[aria-label="Body"] header');
  const act = (id: string) => page.locator(`[data-act="${id}"]`);
  const height = async () => Number(/(\d+) mm/.exec((await body.textContent()) ?? '')?.[1]);
  for (const [key, id] of [
    ['f', 'body-down'],
    ['r', 'body-up'],
  ] as const) {
    const before = await height();
    await page.keyboard.down(key);
    await expect(act(id)).toHaveAttribute('aria-disabled', 'true');
    await page.keyboard.up(key);
    await expect(state(page)).toHaveText('Standing');
    expect(Math.abs((await height()) - before)).toBeGreaterThan(15);
  }
  const high = await height();
  await page.keyboard.down('f');
  await expect.poll(height).toBeLessThan(high - 10);
  await page.keyboard.up('f');
  for (const key of ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight']) {
    await page.keyboard.down(key);
    await expect(body).toContainText(/Tilt (forward|back|left|right) [3-9] deg/);
    await page.keyboard.up(key);
    await expect(state(page)).toHaveText('Standing');
    await page.locator('.dash [data-go="body-level"]').click();
    await expect(body).toContainText('Tilt 0 deg');
    await expect(going).toHaveCount(0);
  }
  await lie(page);
});

/** The fastest turn in rad/s, over at least a tenth of a second each. */
const fastest = (way: { at: number; yaw: number }[]) =>
  Math.max(
    ...way.flatMap((b, i) => {
      const a = way.slice(0, i).findLast((earlier) => b.at - earlier.at > 0.095);
      return a ? [(b.yaw - a.yaw) / (b.at - a.at)] : [];
    }),
  );

test('walks while the arm turns, and the arm does not run when the walk ends', async ({ page }) => {
  const seen = follow(page);
  const orders: { at: number; yaw: number }[] = [];
  page.on('websocket', (socket) => {
    socket.on('framesent', ({ payload }) => {
      const { joints } = JSON.parse(String(payload)) as { joints?: Record<string, number> };
      if (joints?.['limb_yaw'] === undefined) return;
      orders.push({ at: seen.at(-1)?.now ?? NaN, yaw: joints['limb_yaw'] });
    });
  });
  await page.reload();
  await goTo(page, 'Home');
  await stand(page);
  const turned = () => (seen.at(-1)?.at['limb_yaw'] ?? NaN) - start;
  await panelOf(page, 'Arm and gripper');
  await page.locator('.dash [data-go="go-look_ahead"]').click();
  await expect(page.locator('.going')).toHaveCount(0);
  const start = seen.at(-1)?.at['limb_yaw'] ?? NaN;
  await page.keyboard.down('w');
  await expect(state(page)).toContainText('Walking forward');
  orders.length = 0;
  await page.keyboard.down('j');
  await expect.poll(turned).toBeGreaterThan(0.15);
  await page.keyboard.up('w');
  const from = seen.length;
  await expect.poll(turned).toBeGreaterThan(0.7);
  await page.keyboard.up('j');
  await expect(state(page)).toHaveText('Standing');
  const arm = seen.slice(from).map((s) => ({ at: s.now, yaw: s.at['limb_yaw'] ?? NaN }));
  expect(arm.length).toBeGreaterThan(6);
  // The page leads the arm by its own clock, and the robot's goes slower on a busy computer: both are compared on the
  // robot's. The arm may catch up with 0.35 rad/s beside the orders (PACE in motion/limb.py).
  expect(fastest(arm) - fastest(orders)).toBeLessThan(0.35 * 1.2);
  await lie(page);
});
