// Live pictures and scans: they come back by themselves, and a picture that was taken is a file.
import { readFile } from 'node:fs/promises';
import { expect, hide, test } from './setup.ts';

const video = 'Live video from the robot';

test('the video comes back by itself after a gap in the Wi-Fi', async ({ page, open, server }) => {
  await open('/camera', 'lying');
  await expect(page.getByAltText(video)).toBeVisible();
  server.muteSensors(); // the connection looks open and stays silent; everything else goes on
  await expect(page.getByText('Video paused.')).toBeVisible();
  await expect(page.getByText('Trying again by itself...')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Retry' })).toHaveCount(0);
  await expect(page.getByText('Video paused.')).toHaveCount(0);
  await expect(page.getByText(/^[1-9]\d* fps$/)).toBeVisible();
});
test('the video comes back by itself after the camera was gone for 12 seconds', async ({ page, open, server }) => {
  await open('/drive', 'lying');
  await expect(page.getByAltText(video)).toBeVisible();
  server.robot.stalled.set('camera', null);
  await expect(page.getByText('No video')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText('The sensor is not connected.')).toBeVisible();
  await expect(page.getByText('Trying again by itself...')).toBeVisible();
  await page.waitForTimeout(2000);
  server.robot.stalled.delete('camera');
  await expect(page.getByAltText(video)).toBeVisible({ timeout: 3000 });
  await expect(page.getByText('No video')).toHaveCount(0);
});
test('a hidden page asks for no pictures, and has them again when it is seen', async ({ page, open, server }) => {
  await open('/drive', 'lying');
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
  await expect(page.getByText('0.41 m ahead left')).toBeVisible();
  const silence = async (seconds: number) => {
    const until = Date.now() + seconds * 1000;
    while (Date.now() < until) {
      server.muteSensors(); // new connections too
      expect(await fault.count()).toBe(0);
      await page.waitForTimeout(100);
    }
  };
  await silence(5);
  await expect(page.getByText('0.41 m ahead left')).toBeVisible();
  await hide(page);
  await silence(4);
});
test('a lidar that sends nothing is a fault as long as it lasts', async ({ page, open, server }) => {
  await open('/', 'lying');
  await expect(page.getByText('0.41 m ahead left')).toBeVisible();
  server.robot.stalled.set('scan', server.robot.now);
  await expect(page.locator('.bar .fl')).toBeVisible();
  await page.getByRole('navigation', { name: 'Screens' }).getByText('Faults').click();
  // another screen does not ask for scans, and so knows nothing of the lidar
  await expect(page.locator('.bar .fl')).toHaveCount(0);
  await page.getByRole('navigation', { name: 'Screens' }).getByText('Home').click();
  await expect(page.locator('.bar .fl')).toBeVisible();
  server.robot.stalled.delete('scan');
  await expect(page.locator('.bar .fl')).toHaveCount(0);
});
test('Take picture gives a file at once, shows it, and keeps it', async ({ page, open }) => {
  await open('/camera', 'lying');
  const button = page.getByRole('button', { name: 'Take picture' });
  const [file] = await Promise.all([page.waitForEvent('download'), button.click()]);
  expect(file.suggestedFilename()).toMatch(/^robot-7f3a \d{4}-\d\d-\d\d \d\d-\d\d-\d\d\.jpg$/);
  const bytes = await readFile(await file.path());
  expect([...bytes.subarray(0, 2)]).toEqual([0xff, 0xd8]);
  const shown = page.locator('.taken');
  await expect(shown).toContainText(file.suggestedFilename());
  await expect(shown).toContainText('downloads');
  await expect
    .poll(() => shown.locator('img').evaluate((img: HTMLImageElement) => img.naturalWidth))
    .toBeGreaterThan(100);
  await shown.getByRole('button', { name: 'Open Media' }).click();
  await expect(page.getByRole('heading', { name: 'Picture' })).toBeVisible();
});
test('Take picture says when it fails', async ({ page, open, server }) => {
  await open('/camera', 'lying');
  await page.evaluate(() => {
    indexedDB.open = () => {
      throw new Error('no storage');
    };
  });
  const button = page.getByRole('button', { name: 'Take picture' });
  await Promise.all([page.waitForEvent('download'), button.click()]);
  await expect(page.locator('.taken')).toContainText("Media can't keep it in this browser");
  server.robot.stalled.set('camera', null);
  await expect(page.getByText('Video paused.')).toBeVisible();
  await button.click();
  await expect(page.locator('.toast')).toHaveText('No picture taken: there is no video now');
});
