// Live pictures and scans: they come back by themselves. What the robot keeps of them is in media.spec.ts.
import { expect, hide, test, goTo } from './setup.ts';

const video = 'Live video';

test('the video comes back by itself after a gap in the Wi-Fi', async ({ page, open, server }) => {
  await open('/camera', 'lying');
  await expect(page.getByAltText(video)).toBeVisible();
  server.muteSensors(); // the connection looks open and stays silent; everything else goes on
  await expect(page.getByText('Video paused.')).toBeVisible();
  await expect(page.getByText('Retrying...')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Retry' })).toHaveCount(0);
  await expect(page.getByText('Video paused.')).toHaveCount(0);
  await expect(page.getByText(/^[1-9]\d* fps$/)).toBeVisible();
});
test('the video comes back by itself after the camera was gone for 12 seconds', async ({ page, open, server }) => {
  await open('/', 'lying');
  await expect(page.getByAltText(video)).toBeVisible();
  server.robot.stalled.set('camera', null);
  await expect(page.getByText('No video')).toBeVisible();
  await expect(page.getByText('Camera not connected.')).toBeVisible();
  await expect(page.getByText('Retrying...')).toBeVisible();
  await page.waitForTimeout(2000);
  server.robot.stalled.delete('camera');
  await expect(page.getByAltText(video)).toBeVisible();
  await expect(page.getByText('No video')).toHaveCount(0);
});
test('the rate of the lidar is right from the first value shown, and does not climb to it', async ({ page, open }) => {
  await page.addInitScript(() => {
    const seen: string[] = [];
    Object.assign(globalThis, { seen });
    const look = () =>
      seen.push(...(/[\d.]+(?= Hz)/.exec(document.querySelector('.mapfacts')?.textContent ?? '') ?? []));
    new MutationObserver(look).observe(document, { subtree: true, childList: true, characterData: true });
  });
  await open('/lidar', 'lying');
  const seen = () => page.evaluate(() => (globalThis as unknown as { seen: string[] }).seen.map(Number));
  await expect.poll(async () => (await seen()).length).toBeGreaterThan(20);
  const [first = 0, last = 0] = [(await seen())[0], (await seen()).at(-1)];
  expect(first / last).toBeGreaterThan(0.5);
});
test('a hidden page asks for no pictures, and has them again when it is seen', async ({ page, open, server }) => {
  await open('/', 'lying');
  await expect(page.getByAltText(video)).toBeVisible();
  await hide(page);
  await expect.poll(() => server.sensorConnections).toBe(0);
  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { value: false, configurable: true });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await expect(page.getByAltText(video)).toBeVisible();
});
test('no fault of the lidar while only the connection is silent, or the page hidden', async ({
  page,
  open,
  server,
}) => {
  const fault = page.locator('.bar .fl');
  await open('/', 'lying');
  await expect(page.getByRole('img', { name: 'Nearest object 0.41 m, ahead left' })).toBeVisible();
  const silence = async (seconds: number) => {
    const until = Date.now() + seconds * 1000;
    while (Date.now() < until) {
      server.muteSensors(); // new connections too
      expect(await fault.count()).toBe(0);
      await page.waitForTimeout(100);
    }
  };
  await silence(5);
  await expect(page.getByRole('img', { name: 'Nearest object 0.41 m, ahead left' })).toBeVisible();
  await hide(page);
  await silence(4);
});
test('a lidar that sends nothing is a fault as long as it lasts', async ({ page, open, server }) => {
  await open('/', 'lying');
  await expect(page.getByRole('img', { name: 'Nearest object 0.41 m, ahead left' })).toBeVisible();
  server.robot.stalled.set('scan', server.robot.now);
  await expect(page.locator('.bar .fl')).toBeVisible();
  await goTo(page, 'Logs');
  await expect(page.getByRole('region', { name: 'Entries' })).toContainText('Lidar: no data'); // also where nobody draws it
  await goTo(page, 'Home');
  await expect(page.locator('.bar .fl')).toBeVisible();
  server.robot.stalled.delete('scan');
  await expect(page.locator('.bar .fl')).toHaveCount(0);
});
