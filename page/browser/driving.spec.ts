import type { Page } from '@playwright/test';
import { expect, hide, holdMouse, keepStanding, middle, shows, tap, test, slide, posture, goTo } from './setup.ts';

test('taking control does not interrupt the video', async ({ page, open }) => {
  const cameras: string[] = [];
  page.on('websocket', (socket) => {
    if (socket.url().includes('/sensors/camera')) cameras.push(socket.url());
  });
  await open('/', 'standing');
  await expect(page.locator('.cam img')).toBeVisible();
  await keepStanding(page);
  await expect(page.getByRole('button', { name: 'Walk forward' })).toBeVisible();
  // the next pictures have come: by then a new connection would have been opened
  const before = await page.locator('.cam img').getAttribute('src');
  await expect(page.locator('.cam img')).not.toHaveAttribute('src', before ?? '');
  expect(cameras).toHaveLength(1);
});
test('the first press does not wait for the sound of this computer', async ({ page, open, server }) => {
  await page.addInitScript(() => {
    // Firefox stands still while it opens the sound: 0.2 s on a fast computer, longer on one that is busy
    window.AudioContext = class extends AudioContext {
      constructor() {
        super();
        const from = performance.now();
        while (performance.now() - from < 1000);
      }
    };
  });
  await open('/', 'standing');
  await page.getByRole('button', { name: 'Keep standing' }).click();
  await expect.poll(() => server.robot.holder?.kind).toBe('page');
});
for (const [what, has] of [
  ['has no sound', false],
  ['fails to open the sound', true],
] as const)
  test(`a browser that ${what} shows the page and drives`, async ({ page, open, server }) => {
    await page.addInitScript((has) => {
      const broken = function () {
        throw new Error('no sound device');
      };
      Object.defineProperty(window, 'AudioContext', { value: has ? broken : undefined });
    }, has);
    await open('/', 'standing');
    await keepStanding(page);
    await holdMouse(page, 'Walk forward');
    await expect.poll(() => server.robot.status).toBe('moving');
    await page.mouse.up();
  });
test('W walks although the robot refused when control was taken', async ({ page, open, server }) => {
  const { robot } = server;
  const answer = robot.answer.bind(robot);
  let refused = 0;
  robot.answer = (client, message) => {
    if (message.t !== 'arm' || refused) return answer(client, message);
    refused += 1; // as when a servo missed a question at the click
    return { t: 'result', now: robot.now, ok: false, error: 'joint_silent', id: message.id };
  };
  await open('/', 'standing');
  await keepStanding(page);
  await expect.poll(() => refused).toBe(1);
  await expect(page.locator('.toast')).toContainText('is not responding');
  expect(robot.status).toBe('watching');
  await page.keyboard.down('w');
  await expect.poll(() => robot.status).toBe('moving');
  await page.keyboard.up('w');
  await expect.poll(() => robot.status).toBe('ready');
});

test.describe('driving', () => {
  test.beforeEach(async ({ page, open }) => {
    await open('/', 'standing');
    await keepStanding(page);
  });
  const moving = (status: string) => status === 'moving' || status === 'settling';

  test('walks while the button is pressed and stands still after it', async ({ page, server }) => {
    const { robot } = server;
    await holdMouse(page, 'Walk forward');
    await expect.poll(() => robot.stand.y).toBeGreaterThan(0.05);
    await expect(page.locator('.bar')).toContainText('Walking forward');
    await page.mouse.up();
    await expect.poll(() => robot.status).toBe('ready');
    const at = robot.stand.y;
    await page.waitForTimeout(500);
    expect(robot.stand.y).toBe(at);
    expect(robot.holder).toBeDefined();
  });
  test('leaving the button with the mouse is letting go', async ({ page, server }) => {
    await holdMouse(page, 'Turn left');
    await expect.poll(() => server.robot.status).toBe('moving');
    await page.mouse.move(700, 300);
    await expect.poll(() => server.robot.status).toBe('ready');
    await page.mouse.move(...(await middle(page, 'Turn left')));
    await page.waitForTimeout(300);
    expect(server.robot.status).toBe('ready'); // it must be pressed again
  });
  test('a held key goes on in spite of key repeat, and ends with the key', async ({ page, server }) => {
    const { robot } = server;
    await expect(page.locator('.cam img')).toBeVisible(); // without a picture it is one step
    await page.keyboard.down('w');
    for (let i = 0; i < 20; i++) {
      await page.keyboard.down('w'); // Playwright sends these as repeats
      await page.waitForTimeout(30);
    }
    await expect.poll(() => robot.stand.y).toBeGreaterThan(0.15); // one step is a third of that
    await page.keyboard.up('w');
    await expect.poll(() => robot.status).toBe('ready');
  });
  test('a repeat without a first press moves nothing', async ({ page, server }) => {
    await page.evaluate(() => {
      for (let i = 0; i < 5; i++) dispatchEvent(new KeyboardEvent('keydown', { key: 'w', repeat: true }));
    });
    await page.waitForTimeout(300);
    expect(server.robot.status).toBe('ready');
  });
  for (const [what, happens] of [
    ['loses the focus', (page) => page.evaluate(() => dispatchEvent(new Event('blur')))],
    ['is turned', (page) => page.setViewportSize({ width: 856, height: 1100 })],
  ] as [string, (page: Page) => Promise<unknown>][])
    test(`the wish ends when the window ${what}`, async ({ page, server }) => {
      await page.keyboard.down('w');
      await expect.poll(() => server.robot.status).toBe('moving');
      await happens(page);
      await expect.poll(() => server.robot.status).toBe('ready');
      await page.keyboard.down('w'); // still the same press, now only a repeat
      await page.waitForTimeout(300);
      expect(server.robot.status).toBe('ready');
    });
  test('a bar of the browser that comes or goes ends nothing', async ({ page, server }) => {
    const { robot } = server;
    await expect(page.locator('.cam img')).toBeVisible();
    await page.keyboard.down('w');
    await expect.poll(() => robot.status).toBe('moving');
    for (const height of [780, 856]) {
      await page.setViewportSize({ width: 1440, height });
      const at = robot.stand.y;
      await expect.poll(() => robot.stand.y - at).toBeGreaterThan(0.1); // farther than one step
    }
    await page.keyboard.up('w');
    await expect.poll(() => robot.status).toBe('ready');
  });
  test('the wish ends when the page goes away, and control goes back', async ({ page, server }) => {
    await page.keyboard.down('w');
    await expect.poll(() => server.robot.status).toBe('moving');
    await page.evaluate(() => dispatchEvent(new Event('pagehide')));
    await expect.poll(() => moving(server.robot.status)).toBe(false);
    await expect.poll(() => server.robot.holder).toBeUndefined();
    await page.keyboard.down('w'); // still the same press, now only a repeat
    await page.waitForTimeout(300);
    expect(moving(server.robot.status)).toBe(false);
  });
  test('a slide to lie down outlives a moment in which the robot is busy', async ({ page, server }) => {
    await slide(page, 'lie down', 0.5, true);
    server.robot.waiting = true; // a command of this page waits for the servos
    await page.waitForTimeout(250);
    server.robot.waiting = false;
    await page.waitForTimeout(250);
    const track = await page.locator('.psw .track').boundingBox();
    await page.mouse.move((track?.x ?? 0) - 10, track?.y ?? 0);
    await page.mouse.up();
    await expect(page.locator('.bar .st')).toContainText('Lying down');
  });
  test('the wish ends when the tab is hidden, and control goes back', async ({ page, server }) => {
    await page.keyboard.down('w');
    await expect.poll(() => server.robot.status).toBe('moving');
    await hide(page);
    await expect.poll(() => moving(server.robot.status)).toBe(false);
    await expect.poll(() => server.robot.holder).toBeUndefined();
    await expect(page.getByText('Control was released when you left this tab.')).toBeAttached();
  });
  test('Escape while walking is Stop', async ({ page, server }) => {
    await page.keyboard.down('d');
    await expect.poll(() => server.robot.status).toBe('moving');
    await page.keyboard.press('Escape');
    await expect.poll(() => server.robot.status).toBe('stopped');
    await expect(page.locator('.msg')).toContainText('Stopped');
    await page.getByRole('button', { name: 'Details' }).click();
    await expect(page.getByText('The motors hold the robot in place.')).toBeVisible();
  });
  test('Stop works with the mouse while a key is held', async ({ page, server }) => {
    await page.keyboard.down('w');
    await expect.poll(() => server.robot.status).toBe('moving');
    await page.locator('#stop').click();
    await expect.poll(() => server.robot.status).toBe('stopped');
  });
  test('a shortcut of the browser is no drive key', async ({ page, server }) => {
    await page.keyboard.press('Control+d');
    await page.waitForTimeout(200);
    expect(server.robot.status).toBe('ready');
  });
  test('a click is one step', async ({ page, server }) => {
    const { robot } = server;
    const second = await shows(page, 'Step 2 of');
    await page.getByRole('button', { name: 'Walk forward' }).click();
    await expect.poll(() => robot.status).toBe('moving');
    await expect.poll(() => robot.status).toBe('ready');
    expect(robot.stand.y).toBeGreaterThan(0.03);
    expect(await second()).toBe(false);
  });
  test('a run of steps can be canceled', async ({ page, server }) => {
    await page.getByRole('button', { name: '10', exact: true }).click();
    const last = await shows(page, 'Step 10 of 10');
    await tap(page.getByRole('button', { name: 'Walk forward' }));
    await expect(page.getByText('Step 2 of 10')).toBeVisible();
    await page.getByRole('button', { name: 'Cancel', exact: true }).click();
    await expect.poll(() => server.robot.status).toBe('ready');
    expect(await last()).toBe(false);
  });
  test('the line shows where the robot will be, to scale, and is gone when it stands', async ({ page, server }) => {
    const line = page.locator('[data-path=around] .l-way');
    await expect(line).toHaveCount(0);
    await expect(async () => {
      await page.mouse.move(1, 1); // on a slow computer the buttons may have been away when the mouse came
      await page.getByRole('button', { name: 'Walk forward' }).hover();
      await expect(line).toHaveCount(1, { timeout: 5000 });
    }).toPass();
    await page.keyboard.down('w');
    // three seconds at Slow, half of 0.15 m/s; the first ring is 1 m
    await expect
      .poll(() =>
        page.locator('.lidarmap svg').evaluate((svg) => {
          const [way = 0, ring = 1] = ['.l-way', '.l-ring'].map((name) => svg.querySelector<SVGGraphicsElement>(name)?.getBBox().height);
          return way / (ring / 2);
        }),
      )
      .toBeCloseTo(0.225, 2); // prettier-ignore
    await page.keyboard.up('w');
    await page.mouse.move(1, 1);
    await expect.poll(() => server.robot.status).toBe('ready');
    await expect(line).toHaveCount(0);
  });
  test('dragging in the picture of the surroundings steers', async ({ page, server }) => {
    const box = await page.locator('.lidarmap').boundingBox();
    if (!box) throw new Error();
    const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x - 60, y - 90, { steps: 4 });
    await expect.poll(() => server.robot.stand.heading).toBeGreaterThan(0.05); // to the left
    await page.mouse.up();
    await expect.poll(() => server.robot.status).toBe('ready');
  });
  test('a camera that stalls ends the walk of a held key, and only a single step is left', async ({ page, server }) => {
    const { robot } = server;
    await expect(page.locator('.cam img')).toBeVisible();
    await page.keyboard.down('w');
    await expect.poll(() => robot.status).toBe('moving');
    robot.stalled.set('camera', robot.now);
    await expect(page.getByText(/Video paused. Last/)).toBeVisible();
    await expect.poll(() => robot.status).toBe('ready');
    await page.keyboard.down('w'); // still the same press, now only a repeat
    await page.waitForTimeout(300);
    expect(robot.status).toBe('ready');
    await page.keyboard.up('w');
    const at = robot.stand.y;
    await page.keyboard.down('w');
    await expect.poll(() => robot.stand.y).toBeGreaterThan(at + 0.03);
    await expect.poll(() => robot.status).toBe('ready');
    await page.keyboard.up('w');
  });
  test('a camera that disappears ends the walk of a held arrow', async ({ page, server }) => {
    const { robot } = server;
    await expect(page.locator('.cam img')).toBeVisible();
    await holdMouse(page, 'Walk forward');
    await expect.poll(() => robot.status).toBe('moving');
    robot.stalled.set('camera', null);
    // at rest; "watching" when a busy computer held the page up for half a second as well
    await expect.poll(() => robot.status).toMatch(/^(ready|watching)$/);
    await page.mouse.up();
  });
  test('a camera that stalls ends a walk also when React throws away the drawing that noticed it', async ({
    page,
    server,
  }) => {
    // Home reads the age of the picture while it is drawn. After each drawing the panels are measured, and often React then
    // draws Home once more and throws that away, because nothing has changed. Here the clock goes on only in such drawings,
    // so it is always one of them in which the picture becomes too old. By itself it is one now and then, mostly in Firefox.
    const { robot } = server;
    await page.evaluate(() => {
      const [clock, style] = [performance.now.bind(performance), window.getComputedStyle.bind(window)];
      let [now, more]: [number | undefined, number] = [undefined, 0];
      performance.now = () => (now === undefined ? clock() : now + more);
      window.getComputedStyle = (el, pseudo) => {
        if (now !== undefined && el.classList.contains('dash')) {
          more = 50;
          queueMicrotask(() => (more = 0)); // the drawing that may be thrown away comes before this
        }
        return style(el, pseudo);
      };
      const read = Object.getOwnPropertyDescriptor(Storage.prototype, 'getItem')?.value as Storage['getItem'];
      Storage.prototype.getItem = function (this: Storage, key) {
        // Home is being drawn
        if (key === 'walkJoystick') [now, more] = [now === undefined ? now : now + more, 0];
        return Reflect.apply(read, this, [key]);
      };
      Object.assign(window, { freeze: () => (now = clock()) });
    });
    await expect(page.locator('.cam img')).toBeVisible();
    await page.keyboard.down('w');
    await expect.poll(() => robot.status).toBe('moving');
    await page.evaluate(() => (window as unknown as { freeze: () => void }).freeze());
    robot.stalled.set('camera', robot.now);
    await expect(page.getByText(/Video paused. Last/)).toBeVisible();
    await expect.poll(() => robot.status).toBe('ready');
    await page.keyboard.up('w');
  });
  test('a camera that stalls ends a run of steps', async ({ page, server }) => {
    const { robot } = server;
    await expect(page.locator('.cam img')).toBeVisible();
    await page.getByRole('button', { name: '10', exact: true }).click();
    const last = await shows(page, 'Step 10 of 10');
    await tap(page.getByRole('button', { name: 'Walk forward' }));
    await expect(page.getByText('Step 2 of 10')).toBeVisible();
    robot.stalled.set('camera', robot.now);
    await expect.poll(() => robot.status).toBe('ready');
    expect(await last()).toBe(false);
  });
  test('a lidar that stalls ends the walk that is steered on its picture', async ({ page, server }) => {
    const { robot } = server;
    const box = await page.locator('.lidarmap').boundingBox();
    if (!box) throw new Error();
    const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x - 40, y - 90, { steps: 4 });
    await expect.poll(() => robot.status).toBe('moving');
    robot.stalled.set('scan', robot.now);
    await expect.poll(() => robot.status).toBe('ready');
    await page.mouse.move(x + 60, y - 60, { steps: 4 });
    await page.waitForTimeout(300);
    expect(robot.status).toBe('ready');
    await page.mouse.up();
  });
  test('Enter on an arrow is one step, however long it is held and however many a click makes', async ({
    page,
    server,
  }) => {
    const { robot } = server;
    await page.getByRole('button', { name: '10', exact: true }).click();
    await page.getByRole('button', { name: 'Walk forward' }).focus();
    const second = await shows(page, 'Step 2 of');
    for (let i = 0; i < 60; i++) {
      await page.keyboard.down('Enter');
      await page.waitForTimeout(40);
    }
    await expect.poll(() => robot.status).toBe('ready');
    const at = robot.stand.y;
    await page.keyboard.down('Enter'); // it stands, and the key is still held
    await page.waitForTimeout(300);
    expect(robot.stand.y).toBe(at);
    await page.keyboard.up('Enter');
    expect(at).toBeGreaterThan(0.03);
    expect(await second()).toBe(false);
  });
  test('after the window lost the focus a new press of a key works again', async ({ page, server }) => {
    await page.keyboard.down('w');
    await expect.poll(() => server.robot.status).toBe('moving');
    await page.evaluate(() => dispatchEvent(new Event('blur')));
    await expect.poll(() => server.robot.status).toBe('ready');
    await expect(page.getByText('Click here to use the keys')).toBeVisible();
    await page.evaluate(() => dispatchEvent(new Event('focus')));
    await page.keyboard.up('w');
    await page.keyboard.down('w');
    await expect.poll(() => server.robot.status).toBe('moving');
    await expect(page.getByText('Click here to use the keys')).toHaveCount(0);
  });
  test('changing the screen lets go', async ({ page, server }) => {
    await page.keyboard.down('w');
    await expect.poll(() => server.robot.status).toBe('moving');
    await goTo(page, 'Logs');
    await expect.poll(() => server.robot.status).toBe('ready');
  });
  test('another computer takes over', async ({ page, server }) => {
    const { robot } = server;
    await page.keyboard.down('w');
    await expect.poll(() => robot.status).toBe('moving');
    const laptop = server.join('page', 'Laptop');
    robot.answer(laptop, { v: 1, t: 'take', seen: robot.round, from_other: true });
    await expect(page.getByText('Laptop is in control')).toBeVisible();
    await expect.poll(() => robot.status).toBe('watching');
  });
});

test.describe('Stop', () => {
  test('is reachable with the keyboard alone from every screen', async ({ page, open, server }) => {
    await open('/settings/security', 'standing');
    await page.getByLabel('Current password').focus();
    await page.keyboard.press('Escape');
    await page.locator('#stop').focus();
    await page.keyboard.press('Enter');
    await expect.poll(() => server.robot.status).toBe('stopped');
  });
  test('works while a question is open, and closes it', async ({ page, open, server }) => {
    await open('/', 'standing');
    await keepStanding(page);
    await expect.poll(() => server.robot.status).toBe('ready');
    await page.waitForTimeout(300);
    await posture(page).focus();
    await page.keyboard.press('Enter');
    await expect(page.getByRole('dialog')).toContainText('Lie down?');
    await page.locator('#stop').click();
    await expect.poll(() => server.robot.status).toBe('stopped');
    await expect(page.getByRole('dialog')).toHaveCount(0);
  });
  test('says so when the robot does not answer, and goes on after a reload', async ({ page, open, server }) => {
    await open('/', 'standing');
    await keepStanding(page);
    server.dark = true;
    await page.locator('#stop').click();
    await expect(page.getByText('Robot may still be moving').first()).toBeVisible();
    await expect(page.getByText(/If the robot moves, turn off power switch S1, on the right/).first()).toBeVisible();
    expect(server.robot.status).not.toBe('stopped');
    server.dark = false;
    await page.reload();
    await expect.poll(() => server.robot.status).toBe('stopped');
    await expect(page.locator('.msg')).toContainText('Stopped');
  });
  test('is cleared by one click, and the robot can drive again', async ({ page, open, server }) => {
    await open('/', 'stopped');
    await page.locator('.msg').getByRole('button', { name: 'Clear stop' }).click();
    await expect.poll(() => server.robot.status).toBe('ready');
    await expect(page.getByRole('button', { name: 'Walk forward' })).toBeVisible();
  });
  test('turning off the motors asks first', async ({ page, open, server }) => {
    await open('/', 'stopped');
    await page.getByRole('button', { name: 'Details' }).click();
    await page.waitForTimeout(600); // what opens under the mouse is dead for half a second
    await page.getByRole('button', { name: 'Turn off motors...' }).click();
    const ask = page.getByRole('dialog');
    await expect(ask).toContainText('drop');
    await page.waitForTimeout(600);
    await ask.getByRole('button', { name: /Turn off/ }).click();
    await expect.poll(() => server.robot.state().force).toBe('limp');
  });
});

test('the switch stands the robot up and lays it down; a touch or a short slide does nothing', async ({
  page,
  open,
  server,
}) => {
  const { robot } = server;
  await open('/', 'lying');
  const note = page.locator('.toast');
  await posture(page).getByText('Standing').click();
  await expect(note).toHaveText('Slide right to stand up');
  for (const part of [0, 0.5, 0.8]) {
    await slide(page, 'stand up', part);
    await expect(note).toHaveText(part ? 'Slide all the way to stand up' : 'Slide right to stand up');
  }
  await slide(page, 'stand up', 1, true); // there and back again
  await page.mouse.move(10, 300, { steps: 5 });
  await page.mouse.up();
  await page.waitForTimeout(300);
  expect(robot.playing).toBeUndefined();
  await expect(posture(page)).not.toBeChecked();
  await slide(page, 'stand up');
  await expect(page.locator('.bar')).toContainText('Standing up');
  await expect.poll(() => robot.posture).toBe('standing');
  await expect(posture(page)).toBeChecked();
  await slide(page, 'lie down', 0.8);
  await expect(note).toHaveText('Slide all the way to lie down');
  expect(robot.playing).toBeUndefined();
  await slide(page, 'lie down');
  await expect.poll(() => robot.state().force).toBe('limp');
  await expect(page.locator('.bar')).toContainText('Motors off');
});
test('a page that is hidden right after the slide does not make the robot stand up', async ({ page, open, server }) => {
  await open('/', 'lying');
  server.delay = 1000;
  await slide(page, 'stand up');
  await hide(page);
  await page.waitForTimeout(4000);
  expect(server.robot.playing).toBeUndefined();
  expect(server.robot.holder).toBeUndefined();
});
test('of two pages that press Keep standing together one gets control, the other learns who has it', async ({
  page,
  open,
  server,
  browser,
}) => {
  await open('/', 'standing');
  const context = await browser.newContext();
  const second = await context.newPage();
  await second.addInitScript((name) => localStorage.setItem(`used ${name}`, 'yes'), server.robot.info.name);
  await second.goto(server.url);
  const pages = [page, second];
  for (const p of pages) await expect(p.getByRole('button', { name: 'Keep standing' })).toBeVisible();
  server.delay = 100; // neither can see the other one's press
  await Promise.all(
    pages.map((p) => p.getByRole('button', { name: 'Keep standing' }).evaluate((b: HTMLElement) => b.click())),
  );
  const other = 'Another window is in control';
  await expect
    .poll(
      async () =>
        (await Promise.all(pages.map((p) => p.locator('.next').allInnerTexts()))).filter((t) =>
          t.join().includes(other),
        ).length,
    )
    .toBe(1);
  expect(server.robot.last_end).toBeUndefined(); // control was not taken away again
  await context.close();
});
test('the connection is lost and comes back', async ({ page, open, server }) => {
  await open('/', 'standing');
  await keepStanding(page);
  server.dark = true;
  server.cut();
  await expect(page.getByText('Connection lost').first()).toBeVisible();
  await expect(page.getByRole('region', { name: 'Lidar map' })).toContainText(/\d s ago/);
  server.dark = false;
  await expect(page.locator('.bar')).toContainText('Standing');
});
test('a robot that stays away is asked without a WebSocket, and the page comes back with it', async ({
  page,
  open,
  server,
}) => {
  await page.addInitScript(() => {
    // Browsers hold a WebSocket back after others have failed, Firefox longer each time. So none may fail in vain.
    window.WebSocket = class extends WebSocket {
      constructor(address: string | URL) {
        super(address);
        document.body.dataset.sockets = `${Number(document.body.dataset.sockets) + 1}`;
      }
    };
    addEventListener('DOMContentLoaded', () => (document.body.dataset.sockets = '0'));
  });
  let asked = 0;
  page.on('request', (request) => (asked += Number(request.url().endsWith('/session'))));
  const sockets = async () => Number(await page.locator('body').getAttribute('data-sockets'));
  await open('/', 'standing');
  await expect(page.locator('.cam img')).toBeVisible();
  server.dark = true;
  server.cut();
  const retry = page.locator('.msg').getByRole('button', { name: 'Retry' });
  const tried = async (times: number) => {
    const from = asked + (await sockets());
    const press = () => retry.click().then(sockets);
    await expect.poll(async () => (await press()) + asked - from).toBeGreaterThan(times);
    return sockets();
  };
  const opened = await tried(8);
  expect(await tried(4)).toBe(opened);
  server.dark = false;
  await retry.click();
  await expect(retry).toHaveCount(0);
  await expect(page.locator('.cam img')).toBeVisible();
});
test('opens and closes the gripper on Servos', async ({ page, open, server }) => {
  const { robot } = server;
  await open('/servos/gripper', 'standing');
  await keepStanding(page);
  await expect(page.locator('.movers .mv')).toHaveText(['Open', 'Close']);
  const at = () => robot.measured[robot.index('gripper')] ?? 0;
  const [closed, wide] = robot.info.joints[robot.index('gripper')]?.opening ?? [0, 0];
  for (const [angle, percent] of [
    [closed, 0],
    [wide, 100],
    [(closed + wide) / 2, 50],
  ] as const) {
    robot.put({ gripper: angle });
    await expect(page.locator('.pair')).toContainText(`Measured${percent}% open`);
  }
  for (const [name, way] of [
    ['Gripper, open', 1],
    ['Gripper, close', -1],
  ] as const) {
    const before = at();
    await holdMouse(page, name);
    await expect.poll(() => way * (at() - before)).toBeGreaterThan(0.05);
    await page.mouse.up();
    await expect.poll(() => robot.status).toBe('ready');
  }
});
test('moves the arm and the body', async ({ page, open, server }) => {
  const { robot } = server;
  await open('/servos/limb_shoulder', 'standing');
  await keepStanding(page);
  const before = robot.measured[robot.index('limb_shoulder')] ?? 0;
  await holdMouse(page, 'Shoulder, forward'); // back, the folded arm soon meets the top plate
  await expect.poll(() => Math.abs((robot.measured[robot.index('limb_shoulder')] ?? 0) - before)).toBeGreaterThan(0.05);
  await page.mouse.up();
  await expect.poll(() => robot.status).not.toBe('moving'); // a late browser also lets go of the motors' permission
  await goTo(page, 'Home');
  const height = robot.stand.height;
  await holdMouse(page, 'Lower the body');
  await expect.poll(() => robot.stand.height).toBeLessThan(height - 0.004);
  await page.mouse.up();
});
