// Every servo of the drawings can be seen, clicked and reached with the keys, and shows itself in detail.
import { expect, keepStanding, test } from './setup.ts';

for (const [screen, group, first, last] of [
  ['/legs', 'The robot from above', 1, 18],
  ['/arm', 'The arm from the side', 19, 24],
] as const)
  for (const [width, height] of [
    [1440, 900],
    [1280, 720],
  ] as const)
    test(`${screen}: a click on each servo selects just that one, at ${width} x ${height}`, async ({ page, open }) => {
      await page.setViewportSize({ width, height });
      await open(screen, 'standing');
      await keepStanding(page);
      const drawing = page.getByRole('group', { name: group });
      for (let n = first; n <= last; n++) {
        const servo = drawing.getByRole('button', { name: new RegExp(`^Servo ${n},`) });
        const box = await servo.boundingBox();
        if (!box) throw new Error(`servo ${n} is not drawn`);
        // Firefox gives 23.99998 for 24
        expect(Number(Math.min(box.width, box.height).toFixed(3))).toBeGreaterThanOrEqual(24);
        // in the middle and near the rim, where a neighbor may be close
        for (const [x, y] of [
          [0.5, 0.5],
          [0.2, 0.5],
          [0.8, 0.5],
          [0.5, 0.2],
          [0.5, 0.8],
        ] as const) {
          await page.mouse.click(box.x + box.width * x, box.y + box.height * y);
          await expect(page.getByRole('heading', { name: new RegExp(`^Servo ${n},`) })).toBeVisible();
        }
        await expect(servo).toHaveAttribute('aria-current', 'true');
        // what a click shows can be seen without scrolling, and on Arm the controls beside it too
        await expect(page.locator('.figs')).toBeInViewport({ ratio: 1 });
        if (screen === '/arm') await expect(page.locator('.g6')).toBeInViewport({ ratio: 1 });
        await expect(page.locator('.cell[aria-current]')).toHaveAccessibleName(new RegExp(`, servo ${n},`));
      }
    });

test('a click on a servo in the drawing of Home opens it', async ({ page, open }) => {
  await open('/', 'lying');
  await page.getByRole('button', { name: 'Servo 1, left front knee' }).click();
  await expect(page.getByRole('heading', { name: 'Servo 1, left front knee' })).toBeVisible();
});

test('the middle of the folded arm opens the arm, and the end of the camera over it the camera', async ({
  page,
  open,
}) => {
  await open('/', 'lying');
  const current = page.getByRole('navigation', { name: 'Screens' }).locator('[aria-current]');
  const middle = async (part: string) => {
    const box = await page
      .locator('.bodybox .part')
      .filter({ has: page.locator(part) })
      .last()
      .boundingBox();
    if (!box) throw new Error(`${part} is not drawn`);
    return { ...box, cx: box.x + box.width / 2, cy: box.y + box.height / 2 };
  };
  const arm = await middle('.turn');
  const camera = await middle('.cbody');
  expect(Math.abs(arm.cy - camera.cy)).toBeLessThan(camera.height); // the camera is in the way
  await page.mouse.click(arm.cx, arm.cy);
  await expect(current).toHaveText('Arm');
  await page.goBack();
  await page.mouse.click(camera.x + 8, camera.cy);
  await expect(current).toHaveText('Camera');
  await page.goBack();
  await page.locator('.bodybox').getByRole('button', { name: 'Lidar' }).click();
  await expect(current).toHaveText('Lidar');
});

test('the arrow keys reach every part and every servo', async ({ page, open }) => {
  await open('/legs/lf_hip', 'lying');
  const now = () => page.evaluate(() => document.activeElement?.getAttribute('aria-label'));
  await page
    .getByRole('group', { name: 'The robot from above' })
    .getByRole('button', { name: 'Left front leg' })
    .focus();
  const reached = new Set<string>();
  for (let i = 0; i < 27; i++) {
    reached.add((await now()) ?? '');
    await page.keyboard.press('ArrowRight');
  }
  expect([...reached].filter((name) => name.startsWith('Servo '))).toHaveLength(18);
  expect([...reached].filter((name) => !name.startsWith('Servo ') && name.endsWith(' leg'))).toHaveLength(6);
  expect([...reached].slice(-3)).toEqual(['Lidar', 'Camera', 'Arm']);
  expect(await now()).toBe('Left front leg');
  await page.keyboard.press('ArrowDown'); // the next part, not the next servo
  expect(await now()).toBe('Left middle leg');
  await page.keyboard.press('ArrowUp');
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: 'Servo 3, left front upper leg' })).toBeVisible();
});

test('the servos of the arm stay apart when its base has turned, and the picture says where it points', async ({
  page,
  open,
  server,
}) => {
  const { robot } = server;
  await open('/arm', 'lying');
  await expect(page.locator('.side .rt')).toHaveText('Front');
  robot.measured[robot.index('limb_yaw')] = Math.PI / 2;
  await expect(page.locator('.side .rt')).toHaveText('Left');
  await page.getByRole('button', { name: 'Servo 24, gripper' }).click();
  await expect(page.getByRole('heading', { name: 'Servo 24, gripper' })).toBeVisible();
});
