// What the page says about motors, stops, faults, control and the record, as somebody reads it.
import { expect, hold, keepStanding, test } from './setup.ts';

test('after a reload the place of the controls says how to get them', async ({ page, open }) => {
  await open('/drive', 'standing');
  const card = page.locator('.next');
  await expect(card).toContainText('Nobody is in control. Press "Keep standing", above, to take control.');
  await keepStanding(page);
  await expect(card).toHaveCount(0);
  await page.reload();
  await expect(card).toContainText('Nobody is in control.');
});
test('over a connection too slow to drive, the place of the controls says so', async ({ page, open }) => {
  for (const path of ['/drive', '/']) {
    await open(path, 'tooSlow');
    const card = page.locator('.next');
    await expect(card).toContainText('Connection too slow to drive. Move closer to the robot or your Wi-Fi router.');
    await expect(card).not.toContainText('Press "Keep standing"');
  }
});
test('a robot that was halted while it stood up is not said to have its motors off', async ({ page, open, server }) => {
  const { robot } = server;
  await open('/', 'lying');
  await hold(page, 'Hold to stand up');
  await expect.poll(() => robot.playing).toBe('stand');
  await page.locator('#stop').click();
  await expect(page.locator('.panel')).toContainText('Motors on.');
  await expect(page.getByRole('button', { name: 'Turn off motors...' })).toBeVisible();
  await page.waitForTimeout(600); // what opens under the mouse is dead for half a second
  await page.getByRole('button', { name: 'Clear stop' }).click();
  await expect(page.locator('.bar .st')).toHaveText('Motors on');
  expect(robot.posture).toBe('lying');
  await expect(page.getByRole('button', { name: 'Hold to lie down' })).toBeVisible();
  await expect(page.locator('.next')).toContainText('Lie down first, then stand up.');
  await expect(page.locator('.parts')).not.toContainText('Motors off');
});
test('the robot stops for a blocked joint: what to do is in sight, on every page', async ({ page, open, server }) => {
  await open('/drive', 'standing');
  await keepStanding(page);
  server.robot.latch({ kind: 'guard', name: 'guard' }, 'joint_blocked', 'lf_upper');
  const panel = page.locator('.panel');
  await expect(panel).toContainText('Standing with motors on. Something may be pressing against servo');
  for (const name of ['View leg', 'Hold to lie down', 'Turn off motors...', 'Clear stop'])
    await expect(panel.getByRole('button', { name })).toBeVisible();
  await expect(page.locator('.sr[role=alert]')).toHaveText('Stopped: left front upper leg is blocked');
});
test('the reason stays while the robot lies down to protect itself, and after STOP', async ({ page, open, server }) => {
  await open('/drive', 'standing');
  await keepStanding(page);
  server.robot.heat('rf_lower', 81);
  await expect(page.locator('.bar .st')).toHaveText('Lying down...');
  await expect(page.locator('.msg')).toContainText('Right front knee overheated. The robot lies down to protect it.');
  await page.locator('#stop').click();
  await expect(page.locator('.panel')).toContainText('otors on.');
  await expect(page.locator('.panel')).toContainText('Right front knee overheated. Let the robot lie down.');
});
test('a silent lidar and camera stay a fault on every screen until they send again', async ({ page, open, server }) => {
  const { robot } = server;
  await open('/drive', 'lying');
  await expect(page.locator('.cam img')).toBeVisible();
  robot.stalled.set('scan', null).set('camera', null);
  const nav = page.getByRole('navigation', { name: 'Screens' });
  await expect(page.locator('.bar .fl')).toHaveText('2');
  await nav.getByText('Faults').click();
  const list = page.locator('.lines');
  await page.waitForTimeout(1500);
  await expect(list).toContainText("Lidar isn't sending data");
  await expect(list).toContainText("Camera isn't sending data");
  await nav.getByText('Home').click();
  await expect(page.getByRole('button', { name: 'Camera: No data. What this means.' })).toBeVisible();
  await expect(page.locator('.sr[role=status]').last()).toContainText("Caution: Lidar isn't sending data.");
  await nav.getByText('Faults').click();
  robot.stalled.clear();
  await expect(page.getByText('No active faults')).toBeVisible(); // nobody has drawn them meanwhile
});
test('Home says that the camera records', async ({ page, open }) => {
  await open('/camera', 'lying');
  await page.getByRole('button', { name: 'Record video' }).click();
  await page.getByRole('navigation', { name: 'Screens' }).getByText('Home').click();
  await expect(page.getByRole('button', { name: /^Camera: Recording video, 0:\d\d\. What/ })).toBeVisible();
});
test('a filled Log and the list of all faults say from when they count', async ({ page, open }) => {
  await open('/log', 'standing');
  await page.locator('#stop').click();
  await expect(page.getByText(/^Since this page opened at \d\d:\d\d\. Before that, only stops/)).toBeVisible();
  await open('/faults', 'warm');
  await page.getByRole('button', { name: 'All', exact: true }).click();
  await expect(page.getByText(/^Since this page opened at \d\d:\d\d\./)).toBeVisible();
});
test('a short note lies at the bottom, away from "Clear stop"', async ({ page, open, server }) => {
  await open('/', 'stopped');
  await page.getByRole('button', { name: 'Clear stop' }).click();
  await expect(page.locator('.toast')).toHaveText('Stop cleared');
  const box = await page.locator('.toast').boundingBox();
  expect((box?.y ?? 0) + (box?.height ?? 0)).toBeGreaterThan(856 - 40);
  await page.keyboard.press('Escape');
  await expect.poll(() => server.robot.status).toBe('stopped');
  await expect(page.getByText('Stop cleared', { exact: true }).and(page.locator('.toast'))).toHaveCount(0);
});
test('a control board that is silent: what to do first, and the bar after STOP', async ({ page, open, server }) => {
  await open('/drive', 'standing');
  await keepStanding(page);
  server.robot.status = 'not_known';
  await expect(page.locator('.msg')).toContainText('turn off its power switch');
  server.robot.latch = () => undefined; // no answer to a Stop either
  await page.locator('#stop').click();
  await expect(page.locator('.msg')).toContainText('Robot may still be moving');
  await expect(page.locator('.bar .st')).toHaveText('Control board silent');
});
