import type { Page } from '@playwright/test';
import { expect, hide, hold, holdMouse, keepStanding, middle, shows, tap, test } from './setup.ts';

test('taking control does not interrupt the video', async ({ page, open }) => {
  const cameras: string[] = [];
  page.on('websocket', (socket) => {
    if (socket.url().includes('/sensors/camera')) cameras.push(socket.url());
  });
  await open('/drive', 'standing');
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
  await open('/drive', 'standing');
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
    await open('/drive', 'standing');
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
  await open('/drive', 'standing');
  await keepStanding(page);
  await expect.poll(() => refused).toBe(1);
  await expect(page.locator('.toast')).toContainText("doesn't respond");
  expect(robot.status).toBe('watching');
  await page.keyboard.down('w');
  await expect.poll(() => robot.status).toBe('moving');
  await page.keyboard.up('w');
  await expect.poll(() => robot.status).toBe('ready');
});

test.describe('driving', () => {
  test.beforeEach(async ({ page, open }) => {
    await open('/drive', 'standing');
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
  test('a hold outlives a moment in which the robot is busy', async ({ page, server }) => {
    await holdMouse(page, 'Hold to lie down');
    await page.waitForTimeout(300);
    server.robot.waiting = true; // a command of this page waits for the servos
    await page.waitForTimeout(250);
    server.robot.waiting = false;
    await expect(page.locator('.bar .st')).toContainText('Lying down');
    await page.mouse.up();
  });
  test('the wish ends when the tab is hidden, and control goes back', async ({ page, server }) => {
    await page.keyboard.down('w');
    await expect.poll(() => server.robot.status).toBe('moving');
    await hide(page);
    await expect.poll(() => moving(server.robot.status)).toBe(false);
    await expect.poll(() => server.robot.holder).toBeUndefined();
    await expect(page.getByText('You left this page, so it gave up control.')).toBeAttached();
  });
  test('Escape while walking is Stop', async ({ page, server }) => {
    await page.keyboard.down('d');
    await expect.poll(() => server.robot.status).toBe('moving');
    await page.keyboard.press('Escape');
    await expect.poll(() => server.robot.status).toBe('stopped');
    await expect(page.locator('.msg')).toContainText('Stopped');
    await expect(page.getByText('Standing with motors on.')).toBeVisible();
  });
  test('Stop works with the mouse while a key is held', async ({ page, server }) => {
    await page.keyboard.down('w');
    await expect.poll(() => server.robot.status).toBe('moving');
    await page.getByRole('button', { name: 'Stop', exact: true }).click();
    await expect.poll(() => server.robot.status).toBe('stopped');
  });
  test('a shortcut of the browser and typing are no drive keys', async ({ page, server }) => {
    await page.keyboard.press('Control+d');
    await page.waitForTimeout(200);
    expect(server.robot.status).toBe('ready');
    await page.getByRole('switch', { name: 'Keyboard control' }).click();
    await page.keyboard.down('w');
    await page.waitForTimeout(300);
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
    const line = page.locator('[data-path=around] .pline');
    await expect(line).toHaveCount(0);
    await expect(async () => {
      await page.mouse.move(1, 1); // on a slow computer the buttons may have been away when the mouse came
      await page.getByRole('button', { name: 'Walk forward' }).hover();
      await expect(page.getByText(/One step: 0.0[45] m/)).toBeVisible({ timeout: 5000 });
    }).toPass();
    await page.keyboard.down('w');
    await expect(page.getByText(/Next 3 s: 0.2[23] m/)).toBeVisible(); // Slow, half of 0.15 m/s
    const [way, ring] = await page.locator('svg.around').evaluate((svg) =>
      ['[data-path=around] .pline', '.rr'].map((name) => svg.querySelector<SVGGraphicsElement>(name)?.getBBox().height ?? 0),
    ); // prettier-ignore
    expect((way ?? 0) / ((ring ?? 0) / 2)).toBeCloseTo(0.225, 2); // the first ring is 1 m
    await page.keyboard.up('w');
    await page.mouse.move(1, 1);
    await expect.poll(() => server.robot.status).toBe('ready');
    await expect(line).toHaveCount(0);
  });
  test('dragging in the picture of the surroundings steers', async ({ page, server }) => {
    const box = await page.locator('svg.around').boundingBox();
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
    await expect.poll(() => robot.status).toBe('ready');
    await page.mouse.up();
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
    const box = await page.locator('svg.around').boundingBox();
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
    await expect(page.getByText('Click this page to use the keys again.')).toBeVisible();
    await page.evaluate(() => dispatchEvent(new Event('focus')));
    await page.keyboard.up('w');
    await page.keyboard.down('w');
    await expect.poll(() => server.robot.status).toBe('moving');
    await expect(page.getByRole('switch', { name: 'Keyboard control' })).toBeChecked();
  });
  test('changing the screen lets go', async ({ page, server }) => {
    await page.keyboard.down('w');
    await expect.poll(() => server.robot.status).toBe('moving');
    await page.getByRole('navigation', { name: 'Screens' }).getByText('Log').click();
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
    await open('/settings/password', 'standing');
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
    await page.getByRole('button', { name: /^Hold to lie down/ }).focus();
    await page.keyboard.press('Enter');
    await expect(page.getByRole('dialog')).toContainText('Lie down?');
    await page.getByRole('button', { name: 'Stop', exact: true }).click();
    await expect.poll(() => server.robot.status).toBe('stopped');
    await expect(page.getByRole('dialog')).toHaveCount(0);
  });
  test('says so when the robot does not answer, and goes on after a reload', async ({ page, open, server }) => {
    await open('/', 'standing');
    await keepStanding(page);
    server.dark = true;
    await page.getByRole('button', { name: 'Stop', exact: true }).click();
    await expect(page.getByText('Robot may still be moving').first()).toBeVisible();
    await expect(page.getByText('If it moves, turn off its power switch.').first()).toBeVisible();
    expect(server.robot.status).not.toBe('stopped');
    server.dark = false;
    await page.reload();
    await expect.poll(() => server.robot.status).toBe('stopped');
    await expect(page.locator('.msg')).toContainText('Stopped');
  });
  test('is cleared by one click, and the robot can drive again', async ({ page, open, server }) => {
    await open('/drive', 'stopped');
    await page.getByRole('button', { name: 'Clear stop' }).click();
    await expect.poll(() => server.robot.status).toBe('ready');
    await expect(page.getByRole('button', { name: 'Walk forward' })).toBeVisible();
  });
  test('turning off the motors asks first', async ({ page, open, server }) => {
    await open('/', 'stopped');
    await page.getByRole('button', { name: /Show details$/ }).click();
    await page.waitForTimeout(600); // what opens under the mouse is dead for half a second
    await page.getByRole('button', { name: 'Turn off motors...' }).click();
    const ask = page.getByRole('dialog');
    await expect(ask).toContainText('drop');
    await page.waitForTimeout(600);
    await ask.getByRole('button', { name: /Turn off/ }).click();
    await expect.poll(() => server.robot.state().force).toBe('limp');
  });
});

test('stands up after a second of pressing, not before, and lies down', async ({ page, open, server }) => {
  const { robot } = server;
  await open('/', 'lying');
  await tap(page.getByRole('button', { name: 'Hold to stand up' }), 100);
  await page.waitForTimeout(1200);
  expect(robot.playing).toBeUndefined();
  await hold(page, 'Hold to stand up');
  await expect(page.locator('.bar')).toContainText('Standing up');
  await expect.poll(() => robot.posture).toBe('standing');
  await hold(page, 'Hold to lie down');
  await expect.poll(() => robot.state().force).toBe('limp');
  await expect(page.locator('.bar')).toContainText('Motors off');
});
test('a hold goes on when the button moves away under a still hand, and ends when the hand slides off', async ({
  page,
  open,
  server,
}) => {
  const { robot } = server;
  await open('/', 'lying');
  await holdMouse(page, 'Hold to stand up');
  await page.mouse.move(5, 300);
  await page.waitForTimeout(1300);
  await page.mouse.up();
  expect(robot.playing).toBeUndefined();
  await holdMouse(page, 'Hold to stand up');
  await page.waitForTimeout(200);
  await page.locator('.hold').evaluate((el) => (el.style.marginTop = '90px'));
  await expect(page.locator('.bar')).toContainText('Standing up');
  await page.mouse.up();
});
test('a page that is hidden right after the hold does not make the robot stand up', async ({ page, open, server }) => {
  await open('/', 'lying');
  server.delay = 1000;
  await holdMouse(page, 'Hold to stand up');
  await page.waitForTimeout(1100);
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
        (await Promise.all(pages.map((p) => p.locator('.next').innerText()))).filter((t) => t.includes(other)).length,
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
  await expect(page.locator('.parts')).toContainText('No data');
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
  await open('/drive', 'standing');
  await expect(page.locator('.cam img')).toBeVisible();
  server.dark = true;
  server.cut();
  const retry = page.getByRole('button', { name: 'Retry' });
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
test('opens and closes the gripper from its row of the table', async ({ page, open, server }) => {
  const { robot } = server;
  await open('/arm', 'standing');
  await keepStanding(page);
  await expect(page.getByRole('row', { name: 'Gripper' }).locator('.act button')).toHaveText(['Close', 'Open']);
  const at = () => robot.measured[robot.index('gripper')] ?? 0;
  const [closed, wide] = robot.info.joints[robot.index('gripper')]?.opening ?? [0, 0];
  for (const [angle, percent] of [
    [closed, 0],
    [wide, 100],
    [(closed + wide) / 2, 50],
  ] as const) {
    robot.measured[robot.index('gripper')] = angle;
    robot.commanded[robot.index('gripper')] = angle;
    await expect(page.getByRole('row', { name: 'Gripper' })).toContainText(`${percent}% open`);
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
  await open('/arm', 'standing');
  await keepStanding(page);
  const before = robot.measured[robot.index('limb_shoulder')] ?? 0;
  await holdMouse(page, 'Shoulder, forward'); // back, the folded arm soon meets the top plate
  await expect.poll(() => Math.abs((robot.measured[robot.index('limb_shoulder')] ?? 0) - before)).toBeGreaterThan(0.05);
  await page.mouse.up();
  await expect.poll(() => robot.status).not.toBe('moving'); // a late browser also lets go of the motors' permission
  await page.getByRole('navigation', { name: 'Screens' }).getByText('Drive').click();
  const height = robot.stand.height;
  await holdMouse(page, 'Lower the body');
  await expect.poll(() => robot.stand.height).toBeLessThan(height - 0.004);
  await page.mouse.up();
});
