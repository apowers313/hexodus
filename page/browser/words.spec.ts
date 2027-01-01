// What the page says about motors, stops, faults, control and the record, as somebody reads it.
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, keepStanding, test, slide, posture, goTo, menuOf } from './setup.ts';

test('after a reload the place of the controls says how to get them', async ({ page, open }) => {
  await open('/', 'standing');
  const card = page.locator('.next');
  await expect(card).toContainText('Nobody is in control. Press Keep standing to take control.');
  await keepStanding(page);
  await expect(card).toHaveCount(0);
  await page.reload();
  await expect(card).toContainText('Nobody is in control.');
});
test('over a connection too slow to drive, the place of the controls says so', async ({ page, open }) => {
  await open('/', 'tooSlow');
  const card = page.locator('.next');
  await expect(card).toContainText('Connection too slow to drive. Move closer to the robot or your Wi-Fi router.');
  await expect(card).not.toContainText('Press Keep standing');
});
test('a robot that was halted while it stood up is not said to have its motors off', async ({ page, open, server }) => {
  const { robot } = server;
  await open('/', 'lying');
  await slide(page, 'stand up');
  await expect.poll(() => robot.playing).toBe('stand');
  await page.locator('#stop').click();
  await page.getByRole('button', { name: 'Details' }).click();
  await expect(page.locator('.panel')).toContainText('The motors hold the robot in place.');
  await expect(page.getByRole('button', { name: 'Turn off motors...' })).toBeVisible();
  await page.locator('.msg').getByRole('button', { name: 'Clear stop' }).click();
  await expect(page.locator('.bar .st strong')).toHaveText('Motors on');
  expect(robot.posture).toBe('lying');
  await expect(posture(page)).toBeEnabled();
  await expect(posture(page)).not.toBeChecked();
  await expect(page.locator('.next')).toHaveText('Motors on. Slide to stand up.');
});
test('the robot stops for a blocked joint: what to do is in sight, on every page', async ({ page, open, server }) => {
  await open('/', 'standing');
  await keepStanding(page);
  server.robot.latch({ kind: 'guard', name: 'guard' }, 'joint_blocked', 'lf_upper');
  const panel = page.locator('.panel');
  await expect(panel).toContainText('The motors hold the robot in place. Something may be pressing against servo');
  for (const name of ['View servo', 'Turn off motors...'])
    await expect(panel.getByRole('button', { name })).toBeVisible();
  await posture(page).click({ trial: true }); // in the rows, and the panel leaves it free
  await expect(page.locator('.sr[role=alert]')).toHaveText('Stopped: left front upper leg is blocked');
});
test('the reason stays while the robot lies down to protect itself, and after STOP', async ({ page, open, server }) => {
  await open('/', 'standing');
  await keepStanding(page);
  server.robot.heat('rf_lower', 81);
  await expect(page.locator('.bar .st strong')).toHaveText('Lying down...');
  await expect(page.locator('.msg')).toContainText(/^Right front knee overheated, \d+ C/);
  await page.locator('#stop').click();
  await page.getByRole('button', { name: 'Details' }).click();
  await expect(page.locator('.panel')).toContainText('The motors hold the robot in place.');
  await expect(page.locator('.panel')).toContainText('Right front knee overheated. Let the robot lie down.');
});
test('a silent lidar and camera stay a fault on every screen until they send again', async ({ page, open, server }) => {
  const { robot } = server;
  await open('/', 'lying');
  await expect(page.locator('.cam img')).toBeVisible();
  robot.stalled.set('scan', null).set('camera', null);
  await expect(page.locator('.bar .fl')).toHaveText('2');
  await page.locator('.bar .fl').click();
  const list = page.getByRole('region', { name: 'Entries' });
  await page.waitForTimeout(1500);
  await expect(list).toContainText('Lidar: no data');
  await expect(list).toContainText('Camera: no data');
  await expect((await menuOf(page)).getByRole('button', { name: 'Home' }).locator('.sign')).toBeVisible();
  await list.getByText('Camera: no data').click();
  await page.getByRole('button', { name: 'Open Home' }).click();
  await expect(page).toHaveURL(/\/$/);
  await goTo(page, 'Logs');
  await goTo(page, 'Home');
  await expect(page.getByText('No video')).toBeVisible();
  await expect(page.getByRole('region', { name: 'Lidar map' })).toContainText('No data');
  await expect(page.locator('.sr[role=status]').last()).toContainText('Caution: Lidar: no data.');
  await page.locator('.bar .fl').click();
  robot.stalled.clear();
  await expect(page.getByText('No active faults')).toBeVisible(); // nobody has drawn them meanwhile
});
test('Home says that the camera records', async ({ page, open }) => {
  await open('/', 'lying');
  await page.getByRole('button', { name: 'Record video' }).click();
  await expect(page.getByRole('button', { name: /^Recording video, 0:\d\d$/ })).toBeVisible();
  await page.getByRole('button', { name: 'Stop recording' }).click();
  await expect(page.locator('.toast')).toHaveText('Video saved');
  await expect(page.getByRole('button', { name: 'Record video' })).toBeVisible();
});
test('a filled list of Logs says from when it counts', async ({ page, open }) => {
  await open('/log', 'standing');
  await page.locator('#stop').click();
  await expect(page.getByText('Older entries: stops only')).toBeVisible();
  await open('/faults', 'warm');
  await page.getByRole('tab', { name: 'Faults', exact: true }).click();
  await expect(page.getByText(/^Since \d\d:\d\d:\d\d, when this website was opened$/)).toBeVisible();
});
test('a short note stands between the panels, away from every button', async ({ page, open, server }) => {
  await open('/', 'stopped');
  await page.locator('.msg').getByRole('button', { name: 'Clear stop' }).click();
  await expect(page.locator('.toast')).toHaveText('Stop cleared');
  await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).toEqual([]);
  await page.keyboard.press('Escape');
  await expect.poll(() => server.robot.status).toBe('stopped');
  await expect(page.getByText('Stop cleared', { exact: true }).and(page.locator('.toast'))).toHaveCount(0);
});
test('a control board that is silent: what to do first, and the bar after STOP', async ({ page, open, server }) => {
  await open('/', 'standing');
  await keepStanding(page);
  server.robot.status = 'not_known';
  await page.getByRole('button', { name: 'Details' }).click();
  await expect(page.locator('.panel')).toContainText('turn off its power switch');
  server.robot.latch = () => undefined; // no answer to a Stop either
  await page.locator('#stop').click();
  await expect(page.locator('.msg')).toContainText('Robot may still be moving');
  await expect(page.locator('.bar .st strong')).toHaveText('Control board offline');
});
