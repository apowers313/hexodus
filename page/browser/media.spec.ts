// Pictures and videos: the robot keeps them, the page takes, shows, downloads and deletes them.
import type { Locator, Page } from '@playwright/test';
import { expect, plays, test } from './setup.ts';

const button = (page: Page, name: string | RegExp) => page.getByRole('button', { name, exact: true });
const inMedia = (page: Page) => page.getByRole('region', { name: 'Pictures and videos' }).getByRole('listitem');
const yes = async (page: Page) => {
  const ask = page.getByRole('dialog').getByRole('button', { name: 'Delete' });
  await expect(ask).toBeVisible();
  await page.waitForTimeout(600);
  await ask.click();
};
test('a picture is kept on the robot, shown, downloaded and deleted', async ({ page, open, server }) => {
  await open('/camera', 'lying');
  await button(page, 'Take picture').click();
  await expect(page.getByText('Picture saved on the robot')).toBeVisible();
  await button(page, 'Open in Media').click();
  await expect(page.getByRole('heading', { name: /^Picture/ })).toBeVisible();
  const picture = page.locator('.shot img');
  await expect.poll(() => picture.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(100);
  const loading = page.waitForEvent('download');
  await page.getByRole('link', { name: 'Download' }).click();
  expect((await loading).suggestedFilename()).toMatch(/^[\w -]+ \d{4}-\d\d-\d\d \d\d-\d\d-\d\d\.jpg$/);
  await button(page, 'Delete...').click();
  await page.getByRole('dialog').getByRole('button', { name: 'Cancel' }).click();
  expect(server.media).toHaveLength(1);
  await button(page, 'Delete...').click();
  await yes(page);
  await expect(page.getByText('Nothing saved yet')).toBeVisible();
  expect(server.media).toHaveLength(0);
});

test('a video goes on without the page, shows on every screen, and plays', async ({ page, open, server }) => {
  await open('/media', 'lying');
  await button(page, 'Record video').click();
  await expect(inMedia(page)).toContainText('being recorded');
  await expect(page.getByLabel(/^Select Video/)).toBeDisabled();
  await page.goto(`${server.url}/none.svg`);
  expect(server.video).toBeDefined();
  await page.goto(`${server.url}/faults`);
  const item = button(page, /^Recording video, 0:\d\d$/);
  await expect(item).toBeVisible();
  const first = await item.innerText();
  await expect(item).not.toHaveText(first);
  await item.click();
  await page.getByRole('dialog').getByRole('button', { name: 'End video' }).click();
  await expect(item).toHaveCount(0);
  await page.getByRole('navigation', { name: 'Screens' }).getByText('Media').click();
  await expect(page.getByRole('heading', { name: /^Video/ })).toBeVisible();
  await plays(page, 0.5);
  await page.locator('.shot video').evaluate((v: HTMLVideoElement) => (v.currentTime = 2.2)); // needs the index
  await expect.poll(() => page.locator('.shot video').evaluate((v: HTMLVideoElement) => v.currentTime)).toBeGreaterThan(2.3);
}); // prettier-ignore

test('a video of a chosen length ends by itself', async ({ page, open, server }) => {
  await open('/camera', 'lying');
  await button(page, 'For a time').click();
  await page.getByLabel('seconds').fill('0');
  await button(page, 'Record video').click();
  expect(server.video).toBeUndefined();
  await page.getByLabel('seconds').fill('4');
  await button(page, 'Record video').click();
  await expect(page.getByText(/of 0:04/)).toBeVisible();
  await expect(button(page, 'Record video')).toBeVisible();
  expect(server.videoEnded?.why).toBe('time');
});

test('says why a video ended, and why nothing was taken', async ({ page, open, server }) => {
  await open('/camera', 'lying');
  await button(page, 'Record video').click();
  await expect(button(page, 'End video')).toBeVisible();
  server.endVideo('no_space');
  await expect(page.getByText("The last video ended: the robot's storage was almost full.")).toBeVisible();
  server.mediaFails = 'recorder_missing';
  await button(page, 'Take picture').click();
  await expect(page.getByText('The recorder is not running. Try again in a moment.')).toBeVisible();
});

test('several are deleted at once', async ({ page, open, server }) => {
  await open('/media', 'media');
  await expect(inMedia(page)).toHaveCount(4);
  await inMedia(page).nth(0).getByRole('checkbox').check();
  await inMedia(page).nth(3).getByRole('checkbox').check();
  await button(page, 'Delete 2...').click();
  await yes(page);
  await expect(inMedia(page)).toHaveCount(2);
  expect(server.media.map((f) => f.name.slice(0, 14))).toEqual(['video-000003-2', 'picture-000002']);
});

test('a deletion that fails says so, and the others are still deleted', async ({ page, open, server }) => {
  await open('/media', 'media');
  await page.route('**/api/v1/media/picture-000004-*', (route) =>
    route.request().method() === 'DELETE'
      ? route.fulfill({ status: 507, json: { error: { code: 'no_space', message: 'The card cannot be written.' } } })
      : route.fallback(),
  );
  await page.getByRole('checkbox', { name: 'All' }).check();
  await button(page, 'Delete 4...').click();
  await yes(page);
  await expect(inMedia(page)).toHaveCount(1);
  await expect(page.getByRole('region', { name: 'Pictures and videos' }).getByRole('alert')).toHaveText(
    'The card cannot be written.',
  );
  expect(server.media).toHaveLength(1);
});

test('a video is still shown as recorded while the connection is bad', async ({ page, open }) => {
  await open('/camera', 'lying');
  await button(page, 'Record video').click();
  const item = button(page, /^Recording video, 0:\d\d$/);
  await expect(item).toBeVisible();
  const asked = page.waitForEvent('requestfailed', (request) => request.url().endsWith('/api/v1/video'));
  await page.route('**/api/v1/video', (route) => route.abort());
  await asked;
  await page.waitForTimeout(500);
  await expect(item).toBeVisible();
});

test('the address names the picture that is shown, and Back leaves Media', async ({ page, open, server }) => {
  await open('/', 'media');
  await page.getByRole('navigation', { name: 'Screens' }).getByText('Media').click();
  const heading = page.getByRole('region', { name: 'Chosen' }).getByRole('heading');
  await inMedia(page).nth(0).getByRole('checkbox').check();
  await inMedia(page).nth(3).getByRole('button').click();
  const third = server.media[3]?.name ?? '';
  await expect(page).toHaveURL(`${server.url}/media/${third}`);
  await expect(heading).toHaveText('Picture Time not set');
  await expect(inMedia(page).nth(0).getByRole('checkbox')).toBeChecked(); // looking at one keeps what is ticked
  await page.reload();
  await expect(heading).toHaveText('Picture Time not set');
  await inMedia(page).nth(2).getByRole('button').click();
  await page.goBack();
  await expect(page).toHaveURL(`${server.url}/`);
  await page.goto(`${server.url}/media/${third}`);
  await button(page, 'Delete...').click();
  await yes(page);
  await expect(page).toHaveURL(`${server.url}/media/${server.media[0]?.name}`);
  await page.goto(`${server.url}/media/${third}`);
  await expect(page.getByText('This robot has no such picture or video')).toBeVisible();
});

test('on Camera each answer stands under its button, and a row leads to aiming', async ({ page, open }) => {
  await open('/camera', 'lying');
  await button(page, 'Take picture').click();
  await button(page, 'Record video').click();
  const place = async (text: Locator) => {
    const box = await text.boundingBox();
    if (!box) throw new Error('not shown');
    return box.y;
  };
  const order = [
    button(page, 'Take picture'),
    page.getByText('Picture saved on the robot'),
    button(page, 'Open in Media'),
    page.getByText('Recording video,'),
  ];
  for (const text of order) await expect(text).toBeVisible();
  const ys: number[] = [];
  for (const text of order) ys.push(await place(text));
  expect(ys).toEqual([...ys].sort((a, b) => a - b));
  await page.getByRole('button', { name: /^Aim the camera/ }).click();
  await expect(page).toHaveURL(/\/arm$/);
});
