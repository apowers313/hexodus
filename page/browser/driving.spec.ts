import { expect, hold, holdMouse, keepStanding, middle, test } from './setup.ts';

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
    await page.keyboard.down('w');
    for (let i = 0; i < 20; i++) {
      await page.keyboard.down('w'); // Playwright sends these as repeats
      await page.waitForTimeout(30);
    }
    expect(robot.status).toBe('moving');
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
  for (const [what, event] of [
    ['loses the focus', 'blur'],
    ['is resized', 'resize'],
    ['goes away', 'pagehide'],
  ] as const)
    test(`the wish ends when the window ${what}`, async ({ page, server }) => {
      await page.keyboard.down('w');
      await expect.poll(() => server.robot.status).toBe('moving');
      await page.evaluate((name) => dispatchEvent(new Event(name)), event);
      await expect.poll(() => server.robot.status).toBe('ready');
      await page.keyboard.down('w'); // still the same press, now only a repeat
      await page.waitForTimeout(300);
      expect(server.robot.status).toBe('ready');
    });
  test('the wish ends when the tab is hidden, and control goes back', async ({ page, server }) => {
    await page.keyboard.down('w');
    await expect.poll(() => server.robot.status).toBe('moving');
    await page.evaluate(() => {
      Object.defineProperty(document, 'hidden', { value: true, configurable: true });
      document.dispatchEvent(new Event('visibilitychange'));
    });
    await expect.poll(() => moving(server.robot.status)).toBe(false);
    await expect.poll(() => server.robot.holder).toBeUndefined();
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
  test('Step mode makes one step for a click', async ({ page, server }) => {
    const { robot } = server;
    await page.getByRole('button', { name: 'Step', exact: true }).click();
    await page.getByRole('button', { name: 'Walk forward' }).click();
    await expect.poll(() => robot.status).toBe('moving');
    await expect.poll(() => robot.status).toBe('ready');
    expect(robot.stand.y).toBeGreaterThan(0.03);
    expect(robot.stand.y).toBeLessThan(0.15);
  });
  test('a run of steps can be canceled', async ({ page, server }) => {
    await page.getByRole('button', { name: 'Step', exact: true }).click();
    await page.getByRole('button', { name: '10', exact: true }).click();
    await page.getByRole('button', { name: 'Walk forward' }).click();
    await expect(page.getByText('Step 2 of 10')).toBeVisible();
    await page.getByRole('button', { name: 'Cancel' }).click();
    await expect.poll(() => server.robot.status).toBe('ready');
    expect(server.robot.stand.y).toBeLessThan(0.3);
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
    await expect(page.getByText('Press the Stop button on the robot.').first()).toBeVisible();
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
  await holdMouse(page, 'Hold to stand up');
  await page.waitForTimeout(400);
  await page.mouse.up();
  await page.waitForTimeout(900);
  expect(robot.playing).toBeUndefined();
  await hold(page, 'Hold to stand up');
  await expect(page.locator('.bar')).toContainText('Standing up');
  await expect.poll(() => robot.posture).toBe('standing');
  await hold(page, 'Hold to lie down');
  await expect.poll(() => robot.state().force).toBe('limp');
  await expect(page.locator('.bar')).toContainText('Motors off');
});
test('asks about the stand before a robot without calibration stands up', async ({ page, open, server }) => {
  await open('/', 'setup');
  await hold(page, 'Hold to stand up');
  await expect(page.getByRole('dialog')).toContainText('stand');
  expect(server.robot.playing).toBeUndefined();
});
test('the connection is lost and comes back', async ({ page, open, server }) => {
  await open('/', 'standing');
  await keepStanding(page);
  server.dark = true;
  server.cut();
  await expect(page.getByText('Connection lost').first()).toBeVisible();
  await expect(page.locator('.parts')).toContainText('No data');
  server.dark = false;
  await expect(page.locator('.bar')).toContainText('Standing', { timeout: 15_000 });
});
test('moves the limb and the body', async ({ page, open, server }) => {
  const { robot } = server;
  await open('/limb', 'standing');
  await keepStanding(page);
  const before = robot.measured[robot.index('limb_shoulder')] ?? 0;
  await holdMouse(page, 'Shoulder, back');
  await expect.poll(() => Math.abs((robot.measured[robot.index('limb_shoulder')] ?? 0) - before)).toBeGreaterThan(0.05);
  await page.mouse.up();
  await expect.poll(() => robot.status).toBe('ready');
  await page.getByRole('navigation', { name: 'Screens' }).getByText('Legs').click();
  const height = robot.stand.height;
  await holdMouse(page, 'Lower the body');
  await expect.poll(() => robot.stand.height).toBeLessThan(height - 0.004);
  await page.mouse.up();
});
