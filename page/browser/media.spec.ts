// Photos and videos: the robot keeps them, the page takes, shows, downloads and deletes them.
import { readFile } from 'node:fs/promises';
import type { Page } from '@playwright/test';
import { expect, goTo, menuOf, pass, plays, test } from './setup.ts';

const button = (page: Page, name: string | RegExp) => page.getByRole('button', { name, exact: true });
const inMedia = (page: Page) => page.getByRole('region', { name: 'Photos and videos' }).getByRole('listitem');
const selected = (page: Page) => page.getByRole('region', { name: 'Selected' });
const yes = async (page: Page) => {
  const ask = page.getByRole('dialog').getByRole('button', { name: 'Delete', exact: true });
  await expect(ask).toBeVisible();
  await pass(600);
  await ask.click();
};
test('a photo is kept on the robot, shown, downloaded and deleted', async ({ page, open, server }) => {
  await open('/', 'lying');
  await button(page, 'Take photo').click();
  await expect(page.locator('.toast')).toHaveText('Photo saved');
  await goTo(page, 'Media');
  await expect(selected(page)).toContainText('Photo');
  const picture = page.locator('.shot img');
  await expect.poll(() => picture.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(100);
  const loading = page.waitForEvent('download');
  await page.getByRole('link', { name: 'Download' }).click();
  const file = await loading;
  expect(file.suggestedFilename()).toMatch(/^robot-7f3a \d{4}-\d\d-\d\d \d\d-\d\d-\d\d\.jpg$/);
  expect([...(await readFile(await file.path())).subarray(0, 2)]).toEqual([0xff, 0xd8]);
  await button(page, 'Delete...').click();
  await page.getByRole('dialog').getByRole('button', { name: 'Cancel' }).click();
  expect(server.media).toHaveLength(1);
  await button(page, 'Delete...').click();
  await yes(page);
  await expect(page.getByText('No photos or videos')).toBeVisible();
  expect(server.media).toHaveLength(0);
});

test('a video goes on without the page, shows on every screen, and plays', async ({ page, open, server }) => {
  await open('/', 'lying');
  await button(page, 'Record video').click();
  await goTo(page, 'Media');
  await expect(inMedia(page)).toContainText('Recording...');
  await expect(selected(page)).toContainText('You can play it when it ends.');
  await expect(page.getByLabel(/^Select Video/)).toBeDisabled();
  await page.goto(`${server.url}/none.svg`);
  expect(server.video).toBeDefined();
  await page.goto(`${server.url}/logs`);
  const item = button(page, /^Recording video, 0:\d\d$/);
  await expect(item).toBeVisible();
  const first = await item.innerText();
  await expect(item).not.toHaveText(first);
  await item.click();
  await page.getByRole('dialog').getByRole('button', { name: 'Stop recording' }).click();
  await expect(item).toHaveCount(0);
  await goTo(page, 'Media');
  await expect(selected(page)).toContainText('Video');
  await plays(page, 0.5);
  await page.locator('.shot video').evaluate((v: HTMLVideoElement) => (v.currentTime = 2.2)); // needs the index
  await expect.poll(() => page.locator('.shot video').evaluate((v: HTMLVideoElement) => v.currentTime)).toBeGreaterThan(2.3);
}); // prettier-ignore

test('everything is recorded from Media, and every screen says so', async ({ page, open, server }) => {
  await open('/media', 'lying');
  await expect(page.getByText('It shows your home and who is in it.')).toBeVisible();
  await button(page, 'Record everything').click();
  await expect(inMedia(page)).toContainText('Recording...');
  await expect(page.getByText(/^Recording everything: \d+ pictures/)).toBeVisible();
  await goTo(page, 'Logs');
  await button(page, /^Recording everything, 0:\d\d$/).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Stop recording' }).click();
  await expect(button(page, /^Recording everything/)).toHaveCount(0);
  expect(server.recordingEnded?.why).toBe('asked');
  await goTo(page, 'Media');
  await expect(selected(page)).toContainText('This page cannot play a recording of everything.');
  const loading = page.waitForEvent('download');
  await page.getByRole('link', { name: 'Download' }).click();
  expect((await loading).suggestedFilename()).toMatch(/\.mcap$/);
});

test('a recording that is played says that it is no robot, and can be paused', async ({ page, open, server }) => {
  server.robot.info.replay = 'recording-000001-20270102T101500Z.mcap';
  server.replay = { at: 3, length: 60, paused: false, time: '2027-01-02T10:15:03Z' };
  await open('/', 'standing');
  const bar = page.getByRole('region', { name: 'Replay' });
  await expect(bar).toContainText('Recording, not the robot');
  await bar.getByRole('button', { name: 'Pause' }).click();
  await expect(bar.getByRole('button', { name: 'Play' })).toBeVisible();
  await bar.getByRole('slider').fill('30');
  await expect(bar).toContainText('0:30 of 1:00');
  expect(server.replay).toMatchObject({ at: 30, paused: true });
  await expect(button(page, 'STOP')).toHaveCount(0);
});

for (const [width, height] of [
  [1440, 900],
  [390, 844],
] as const)
  test(`a recording that is played has nothing to stop or to steer, at ${width} x ${height}`, async ({
    page,
    open,
    server,
  }) => {
    await page.setViewportSize({ width, height });
    server.robot.info.replay = 'recording-000001-20270102T101500Z.mcap';
    server.replay = { at: 3, length: 60, paused: false, time: '2027-01-02T10:15:03Z' };
    const movers = page.locator('[data-act], [data-go], .stick, .posture, .stop, .stop2, .next, .msg .act, .movers .b');
    for (const state of ['program', 'stopped']) {
      for (const path of ['/robot/limb_elbow', '/']) {
        await open(path, state); // on a robot both keys are Stop now
        await expect(page.locator('.bar .st strong')).toContainText(
          state === 'program' ? 'Walking forward' : 'Stopped',
        );
        for (const key of ['Escape', ' ', 'w', '7', 'n', 'p', 'b', '?']) await page.keyboard.press(key);
        await pass(3000); // a Stop that nobody confirms is told after 2 s
        expect(server.stopsReceived).toBe(0);
        await expect(movers).toHaveCount(0);
        await expect(page.getByText('Robot may still be moving')).toHaveCount(0);
        await expect(page.getByRole('dialog')).toHaveCount(0);
      }
    }
    const last = (await menuOf(page)).getByRole('button', { name: 'Shut down...' });
    await expect(last).toHaveAttribute('aria-disabled', 'true');
    await page.keyboard.press('Escape'); // closes what is open, as everywhere
    await expect(page.locator('#pop')).toHaveCount(0);
    expect(server.stopsReceived).toBe(0);
  });

test('says why a video ended, and why nothing was taken', async ({ page, open, server }) => {
  await open('/', 'lying');
  await button(page, 'Record video').click();
  await expect(button(page, 'Stop recording')).toBeVisible();
  server.endVideo('no_space');
  await expect(button(page, 'Record video')).toBeVisible();
  server.mediaFails = 'recorder_missing';
  await button(page, 'Take photo').click();
  await expect(page.locator('.toast')).toHaveText('The recorder is not running. Try again in a moment.');
  await goTo(page, 'Media');
  await expect(page.getByText('The last video ended: storage almost full.')).toBeVisible();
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
  await inMedia(page).nth(0).getByRole('checkbox').check();
  await button(page, 'Select all').click();
  await button(page, 'Delete 4...').click();
  await yes(page);
  await expect(inMedia(page)).toHaveCount(1);
  await expect(page.getByRole('main').getByRole('alert')).toHaveText('The card cannot be written.');
  expect(server.media).toHaveLength(1);
});

test('a video is still shown as recorded while the connection is bad', async ({ page, open }) => {
  await open('/', 'lying');
  await button(page, 'Record video').click();
  const item = button(page, /^Recording video, 0:\d\d$/);
  await expect(item).toBeVisible();
  let failed = 0;
  page.on('requestfailed', (request) => (failed += Number(request.url().endsWith('/api/v1/video'))));
  await page.route('**/api/v1/video', (route) => route.abort());
  await expect.poll(() => failed).toBeGreaterThan(0);
  await pass(500);
  await expect(item).toBeVisible();
});

test('the address names the picture that is shown, and Back leaves Media', async ({ page, open, server }) => {
  await open('/', 'media');
  await goTo(page, 'Media');
  await inMedia(page).nth(0).getByRole('checkbox').check();
  await inMedia(page).nth(3).getByRole('button').click();
  const third = server.media[3]?.name ?? '';
  await expect(page).toHaveURL(`${server.url}/media/${third}`);
  await expect(selected(page)).toContainText('No date');
  await expect(inMedia(page).nth(0).getByRole('checkbox')).toBeChecked(); // looking at one keeps what is ticked
  await page.reload();
  await expect(selected(page)).toContainText('No date');
  await inMedia(page).nth(2).getByRole('button').click();
  await page.goBack();
  await expect(page).toHaveURL(`${server.url}/`);
  await page.goto(`${server.url}/media/${third}`);
  await button(page, 'Delete...').click();
  await yes(page);
  await expect(page).toHaveURL(`${server.url}/media`);
  await expect(inMedia(page).nth(0)).toHaveAttribute('aria-current', 'true');
  await page.goto(`${server.url}/media/${third}`);
  await expect(page.getByText('Photo or video not found')).toBeVisible();
});

test('Media renews its list by itself, and keeps what is ticked', async ({ page, open, server }) => {
  await open('/media', 'media');
  await inMedia(page).nth(1).getByRole('checkbox').check();
  server.keep('picture'); // another page took one
  await expect(inMedia(page)).toHaveCount(5);
  await expect(inMedia(page).nth(2).getByRole('checkbox')).toBeChecked();
  await expect(button(page, 'Delete 1...')).toBeVisible();
});

test('the list has the same photos and videos, and is still chosen after a reload', async ({ page, open, server }) => {
  await open('/media', 'media');
  await button(page, 'List').click();
  await page.reload();
  const rows = page.getByRole('table', { name: 'Photos and videos' }).getByRole('row');
  await expect(rows).toHaveCount(5);
  await expect(rows.nth(2)).toContainText('1 min 32 s');
  await rows.nth(2).click();
  await expect(page).toHaveURL(`${server.url}/media/${server.media[1]?.name}`);
  await rows.nth(3).getByRole('checkbox').check(); // ticks it, and does not open it
  await expect(page).toHaveURL(`${server.url}/media/${server.media[1]?.name}`);
});

test.describe('on a phone', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });
  test('the chosen photo opens over the grid, with both buttons in view', async ({ page, open, server }) => {
    await open('/media', 'media');
    await inMedia(page).nth(0).getByRole('button').tap();
    const over = page.getByRole('dialog');
    const [load, remove] = [
      over.getByRole('link', { name: 'Download' }),
      over.getByRole('button', { name: 'Delete...' }),
    ];
    for (const one of [load, remove]) await expect(one).toBeInViewport({ ratio: 1 });
    const [a, b] = [await load.boundingBox(), await remove.boundingBox()];
    if (!a || !b) throw new Error('not shown');
    expect(b.x - a.x - a.width).toBeGreaterThanOrEqual(24);
    await over.getByRole('button', { name: 'Close' }).tap();
    await expect(over).toHaveCount(0);
    await inMedia(page).nth(0).getByRole('button').tap();
    await remove.tap();
    await yes(page);
    await expect(over).toHaveCount(0);
    expect(server.media).toHaveLength(3);
  });
});
