// The page with the real guard, walking, web, lidar and camera program. Every test leaves the robot lying, without a stop.
import { expect, type Page } from '@playwright/test';
import { holdMouse, plays } from '../browser/setup.ts';
import type { LiveOut } from '../src/contract/live.out.ts';
import { wifi } from '../browser/wifi.ts';
import { atRobot, button, goTo, lie, PAGE_ADDRESS, PAGE_PASSWORD, stand, state, test } from './hands.ts';

test('walks, and does not go on without camera or lidar', async ({ page }) => {
  await goTo(page, 'Drive');
  await stand(page);
  await expect(page.locator('.cam img')).toBeVisible();
  await page.keyboard.down('w');
  await expect(state(page)).toContainText('Walking forward');
  await atRobot('fault camera-missing');
  await expect(state(page)).toHaveText('Standing');
  await page.keyboard.up('w');
  await atRobot('clear camera-missing');
  await expect(page.locator('.pics').getByText(/Video paused|No video/)).toHaveCount(0);

  const box = await page.locator('svg.around').boundingBox();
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
  await goTo(page, 'Drive');
  await stand(page);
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
  await page.goto(air.address); // the same computer at another port: it stays signed in
  await button(page, 'Continue').click();
  await goTo(page, 'Drive');
  await stand(page);
  await expect(page.locator('.cam img')).toBeVisible();
  const busy = (ms: number) =>
    page.evaluate((time) => {
      const end = performance.now() + time;
      while (performance.now() < end);
    }, ms);
  // on a computer with much to do a gap of its own may come in between: then, too, one more press goes on
  const walks = () =>
    expect(async () => {
      await page.keyboard.up('w');
      await page.keyboard.down('w');
      await expect(state(page)).toContainText('Walking forward', { timeout: 5000 });
    }).toPass();
  for (const happens of [() => air.gap(700), () => air.gap(1300), () => busy(700)]) {
    await walks();
    await happens();
    await expect(state(page)).toHaveText('Standing'); // with the key still down
    await expect(page.locator('.toast')).toContainText('Press again');
    await expect(button(page, 'Walk forward')).toBeVisible();
    await walks();
    await page.keyboard.up('w');
    await expect(state(page)).toHaveText('Standing');
  }
  await lie(page);
  air.close();
});

test('Stop wins over clearing the stop before it', async ({ page }) => {
  await goTo(page, 'Drive');
  await stand(page);
  await holdMouse(page, 'Turn left');
  await expect(state(page)).toContainText('Turning left');
  await page.keyboard.press('Escape');
  await page.mouse.up();
  await expect(state(page)).toHaveText('Stopped');
  await page.waitForTimeout(600); // what opens under the mouse is dead for half a second
  // both presses in one moment, so that the second one is on its way before the first is answered
  await page.evaluate(() => {
    const clear = [...document.querySelectorAll('button')].find((b) => b.textContent === 'Clear stop');
    clear?.click();
    document.querySelector<HTMLElement>('#stop')?.click();
  });
  const said: string[] = [];
  for (let i = 0; i < 30; i++) {
    said.push(...(await page.locator('.toast').allInnerTexts()));
    await page.waitForTimeout(30);
  }
  expect(said).toEqual([]);
  await expect(state(page)).toHaveText('Stopped');
  await page.waitForTimeout(600);
  await button(page, 'Clear stop').click();
  await expect(page.getByText('Stop cleared').first()).toBeVisible();
  await expect(state(page)).toHaveText('Standing');
  await lie(page);
});

test('a second computer learns who has control', async ({ page, browser }) => {
  await stand(page);
  const context = await browser.newContext();
  const second = await context.newPage();
  await second.goto(PAGE_ADDRESS);
  await second.getByLabel('Password').fill(PAGE_PASSWORD);
  await second.keyboard.press('Enter');
  await button(second, 'Continue').click();
  await expect(second.getByRole('heading', { name: /^(Mac|\w+ computer)( \d+)? is in control$/ })).toBeVisible();
  await button(second, 'Take control').click();
  await expect(page.getByRole('heading', { name: /^(Mac|\w+ computer)( \d+)? is in control$/ })).toBeVisible();
  await lie(second);
  await context.close();
});

test('takes a picture and records a video with the camera of the robot, and the video plays', async ({ page }) => {
  await page.goto(`${PAGE_ADDRESS}/media`);
  await button(page, 'Take picture').click();
  await expect(page.getByRole('heading', { name: /^Picture/ })).toBeVisible();
  const picture = page.locator('.shot img');
  await expect.poll(() => picture.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(300);
  await button(page, 'For a time').click();
  await page.getByLabel('seconds').fill('4');
  await button(page, 'Record video').click();
  await expect(button(page, /^Recording video/)).toBeVisible();
  await expect(button(page, /^Recording video/)).toHaveCount(0);
  await page
    .getByRole('button', { name: /^Video/ })
    .first()
    .click();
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
  await goTo(page, 'Drive');
  await stand(page);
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
  await page.keyboard.press('f', { delay: 900 });
  for (const key of ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight']) {
    await page.keyboard.down(key);
    await expect(body).toContainText(/Tilt [3-9] deg/);
    await page.keyboard.up(key);
    await expect(state(page)).toHaveText('Standing');
    await page.waitForTimeout(350); // X right after a body key counts as a slip of the finger
    await page.keyboard.press('x');
    await expect(body).toContainText('Tilt 0 deg');
    await expect(going).toHaveCount(0);
  }
  await lie(page);
});

test('walks while the arm turns, and the arm does not run when the walk ends', async ({ page }) => {
  const seen = follow(page);
  await page.reload();
  await goTo(page, 'Drive');
  await stand(page);
  const turned = () => (seen.at(-1)?.at['limb_yaw'] ?? NaN) - start;
  await page.locator('.dash [data-go="go-look_ahead"]').click();
  await expect(page.locator('.going')).toHaveCount(0);
  const start = seen.at(-1)?.at['limb_yaw'] ?? NaN;
  await page.keyboard.down('w');
  await expect(state(page)).toContainText('Walking forward');
  await page.keyboard.down('j');
  await expect.poll(turned).toBeGreaterThan(0.15);
  await page.keyboard.up('w');
  const from = seen.length;
  await expect.poll(turned).toBeGreaterThan(0.7);
  await page.keyboard.up('j');
  await expect(state(page)).toHaveText('Standing');
  // over at least a tenth of a second of the robot's own clock
  const speeds = seen.slice(from).flatMap((b, i, all) => {
    const a = all.slice(0, i).findLast((s) => b.now - s.now > 0.095);
    return a ? [((b.at['limb_yaw'] ?? 0) - (a.at['limb_yaw'] ?? 0)) / (b.now - a.now)] : [];
  });
  expect(speeds.length).toBeGreaterThan(5);
  expect(Math.max(...speeds) / ((15 * Math.PI) / 180)).toBeLessThan(1.7);
  await lie(page);
});
