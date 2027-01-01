// Every servo of the drawings can be seen, clicked and reached with the keys, and shows itself in detail.
import { expect, test } from './setup.ts';

test('a click on a servo in the drawing of Home opens it', async ({ page, open }) => {
  await open('/', 'lying');
  await page.getByRole('button', { name: 'Servo 1, left front knee' }).click();
  await expect(page.getByRole('heading', { name: 'Left front knee' })).toBeVisible();
});

test('the camera over the folded arm opens the camera, and the arm in front of and behind it the arm', async ({
  page,
  open,
}) => {
  await open('/', 'lying');
  const current = page.locator('.nav [aria-current], .tabs.title [aria-selected=true]').last(); // the menu, or the tab
  const camera = await page.locator('.bodybox .cbody').boundingBox();
  const arm = await page.locator('.bodybox').getByRole('button', { name: 'Arm' }).boundingBox();
  if (!camera || !arm) throw new Error('not drawn');
  for (const share of [0.1, 0.5, 0.9]) {
    await page.mouse.click(camera.x + camera.width * share, camera.y + camera.height / 2);
    await expect(current).toHaveText('Camera');
    await page.goBack();
  }
  expect(arm.y + arm.height - camera.y - camera.height).toBeGreaterThan(24);
  await page.mouse.click(arm.x + arm.width / 2, arm.y + arm.height - 8);
  await expect(page).toHaveURL(/\/servos\/limb_yaw$/);
  await page.goBack();
  await page.locator('.bodybox').getByRole('button', { name: 'Lidar' }).click();
  await expect(current).toHaveText('Lidar');
});

test('the arrow keys reach every part and every servo', async ({ page, open }) => {
  await open('/', 'lying');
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
  expect([...reached].slice(-3)).toEqual(['Lidar', 'Arm', 'Camera']);
  expect(await now()).toBe('Left front leg');
  await page.keyboard.press('ArrowDown'); // the next part, not the next servo
  expect(await now()).toBe('Left middle leg');
  await page.keyboard.press('ArrowUp');
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: 'Left front upper leg' })).toBeVisible();
});

test('the picture from the side says where the arm points', async ({ page, open, server }) => {
  const { robot } = server;
  await open('/drive', 'lying');
  await expect(page.locator('.side .rt')).toHaveText('Front');
  robot.measured[robot.index('limb_yaw')] = Math.PI / 2;
  await expect(page.locator('.side .rt')).toHaveText('Left');
});
