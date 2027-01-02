// How large everything is, with a mouse and with a finger.
import { deckOf } from '../src/ui/deck.ts';
import { GROUPS } from '../src/ui/screens.ts';
import type { Page } from '@playwright/test';
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, keepStanding, pass, test } from './setup.ts';

const SCREENS: [path: string, state: string][] = [
  ['/', 'lying'],
  ['/', 'stopped'],
  ['/robot/gripper', 'lying'],
  ['/robot', 'lying'],
  ['/sensors', 'lying'],
  ['/computer', 'lying'],
  ['/media', 'media'],
  ['/logs/active', 'hot'],
  ['/logs/all', 'stopped'],
  ['/settings', 'lying'],
  ...Object.keys(GROUPS).map((group): [string, string] => [`/settings/${group}`, 'lying']),
];

test.describe('with a finger', () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });
  for (const [path, state] of SCREENS)
    test(`${path}, ${state}: 44 for what acts on the robot and 28 for the rest, upright and lying`, async ({ page, open }) => {
      await open(path, state);
      await pass(300);
      for (const [width, height] of [[390, 844], [844, 390], [1024, 768]] as const) {
        await page.setViewportSize({ width, height });
        await pass(150);
        await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: true, signIn: false }), `${width} x ${height}`).toEqual([]);
      }
      await page.setViewportSize({ width: 390, height: 844 });
      await page.evaluate(() => (document.documentElement.dataset['text'] = 'large'));
      await pass(200);
      await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: true, signIn: false }), '390, text size Large').toEqual([]);
    }); // prettier-ignore
});

/** The page measures a new window only after it is drawn: until then a button may be there that this window has not. */
async function laidOut(page: Page, keys: boolean, w: number, h: number) {
  const drawn = () =>
    page.evaluate(() => ({
      layout: document.querySelector('.home')?.getAttribute('data-layout'),
      opens: [...document.querySelectorAll('.opener')].some((e) => e.textContent === 'Body'),
      room: document.querySelector('.home')?.parentElement?.clientHeight ?? 0,
    }));
  await expect
    .poll(async () => {
      const { layout, opens, room } = await drawn();
      const deck = deckOf({ w, h, room, finger: true, keys, arm: true });
      return layout === deck.layout && opens === (layout !== 'wide' && !deck.body);
    })
    .toBe(true);
}
test.describe('Home with a finger', () => {
  test.use({ hasTouch: true, viewport: { width: 844, height: 390 } });
  const WINDOWS = [[844, 390], [390, 844], [390, 664], [375, 667], [360, 640], [320, 568], [667, 375], [760, 320], [1024, 768], [768, 1024]] as const;
  const PANELS = { closed: {}, open: { 'panel map': '{"open":true}', 'panel robot': '{"open":true}' } };
  for (const [controls, state, panels] of (['joysticks', 'keyboard'] as const).flatMap((c) =>
    ['lying', 'standing', 'stopped', 'other'].flatMap((s) => (['closed', 'open'] as const).map((p) => [c, s, p] as const)),
  ))
      test(`${controls}, ${state}, panels ${panels}: everything fits in every window, with each group open`, async ({ page, open }) => {
        await open('/', state, { controls, stored: PANELS[panels] });
        if (state === 'standing') await keepStanding(page);
        for (const [width, height] of WINDOWS) {
          await page.setViewportSize({ width, height });
          await laidOut(page, controls === 'keyboard', width, height);
          for (const tray of ['', 'Body', 'Arm']) {
            const opener = page.locator('.opener', { hasText: tray });
            if (tray && (state !== 'standing' || !(await opener.isVisible()))) continue;
            if (tray) await opener.click();
            await pass(150); // what was pressed is drawn
            const faults = () => page.evaluate(faultsOfLayout, { zoomed: false, signIn: false });
            await expect.poll(faults, `${width} x ${height} ${tray}`).toEqual([]);
            const shut = page.locator('.shut').filter({ visible: true });
            if (tray && (await shut.count())) await shut.click();
          }
        }
      });
  for (const controls of ['joysticks', 'keyboard'] as const)
    test(`${controls}: the body's group has room for its longest words, tilted two ways at once`, async ({ page, open }) => {
      await open('/', 'standing', { controls });
      await keepStanding(page);
      for (const key of ['ArrowUp', 'ArrowRight']) await page.keyboard.down(key);
      const title = page.locator('.group[aria-label="Body"] header');
      await expect(title).toContainText('Tilt forward 9, right 9 deg');
      for (const key of ['ArrowUp', 'ArrowRight']) await page.keyboard.up(key);
      for (const [width, height] of WINDOWS) {
        await page.setViewportSize({ width, height });
        await laidOut(page, controls === 'keyboard', width, height);
        const opener = page.locator('.opener', { hasText: 'Body' });
        if (await opener.isVisible()) await opener.click();
        await pass(150);
        // the note that the way ahead is not in view comes with the tilt, and is not what is looked at here
        const faults = async () =>
          (await page.evaluate(faultsOfLayout, { zoomed: false, signIn: false })).filter((fault) => !/vnote|middle of the picture/.test(fault));
        await expect.poll(faults, `${width} x ${height}`).toEqual([]);
        const shut = page.locator('.shut').filter({ visible: true });
        if (await shut.count()) await shut.click();
      }
    });
}); // prettier-ignore

test('with a mouse a list is one line a row', async ({ page, open, server }) => {
  const rows = (of: string) =>
    page.locator(of).evaluateAll((all) => [...new Set(all.map((e) => Math.round(e.getBoundingClientRect().height)))]);
  await open('/settings/safety', 'lying');
  await expect(page.getByRole('cell', { name: 'Lies down' }).first()).toBeVisible();
  for (const height of await rows('.t tbody tr')) expect(height).toBeLessThanOrEqual(28);
  await open('/settings/robot', 'lying');
  await expect(page.getByRole('rowheader', { name: 'speed.x' })).toBeVisible();
  for (const height of await rows('.t tbody tr')) expect(height).toBeLessThanOrEqual(28);
  await open('/settings/maintenance', 'lying');
  await expect(page.getByText('No problems found')).toBeVisible();
  for (const height of await rows('.t tbody tr')) expect(height).toBeLessThanOrEqual(28);
  const all = Object.fromEntries(server.robot.info.joints.map((j) => [j.name, 'good' as const]));
  server.selfCheck = { ...server.selfCheck, servos: server.servos(all, 'Turns from -34 to 34 degrees.') };
  await expect(page.getByRole('columnheader', { name: 'Range (deg)' })).toHaveCount(2);
  for (const height of await rows('.t tbody tr')) expect(height).toBeLessThanOrEqual(28);
});

test('a press anywhere on the row of a switch turns it', async ({ page, open }) => {
  await open('/settings/device', 'lying');
  const sound = page.getByRole('switch', { name: 'Increase contrast' });
  await expect(sound).not.toBeChecked();
  await page.getByText('Increase contrast', { exact: true }).click();
  await expect(sound).toBeChecked();
});

test('larger text set in the browser makes the text larger, and the heights grow with it', async ({ page, open }) => {
  const size = (of: string, what: 'font' | 'height') =>
    page
      .locator(of)
      .first()
      .evaluate((e, what) => (what === 'font' ? parseFloat(getComputedStyle(e).fontSize) : e.getBoundingClientRect().height), what); // prettier-ignore
  const all = async () => [
    await size('.fr > div > span', 'font'), await size('.fr .b', 'height'), await size('.bar', 'height'), await size('#stop', 'height'),
  ]; // prettier-ignore
  await open('/settings/device', 'lying');
  const before = await all();
  for (const path of ['/settings/device', '/', '/settings/robot', '/settings/system', '/settings/security', '/robot', '/sensors', '/logs/all', '/media']) {
    await open(path, 'lying');
    await page.evaluate(() => (document.documentElement.style.fontSize = '32px')); // what a browser does for a reader who chose twice the usual size
    await pass(200);
    if (path === '/settings/device') expect(await all()).toEqual(before.map((v) => v * 2));
    await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: true, signIn: false }), path).toEqual([]);
  } // prettier-ignore
});
test('Text size Large makes every text larger', async ({ page, open }) => {
  await open('/settings/device', 'lying');
  const font = () => page.getByText('Appearance').evaluate((e) => getComputedStyle(e).fontSize);
  expect(await font()).toBe('13px');
  await page.getByRole('group', { name: 'Text size' }).getByRole('button', { name: 'Large' }).click();
  expect(await font()).toBe('16px');
  for (const [path, state] of SCREENS) {
    await open(path, state);
    await pass(200);
    expect(await page.locator('body').evaluate((e) => getComputedStyle(e).fontSize)).toBe('16px');
    await expect.poll(() => page.evaluate(faultsOfLayout, { zoomed: true, signIn: false }), path).toEqual([]);
  }
});

for (const hasTouch of [false, true])
  test.describe(hasTouch ? 'a button under a finger' : 'a button with a mouse', () => {
    test.use({ hasTouch });
    test('has little margin round its text', async ({ page, open }) => {
      await open('/settings/robot', 'lying');
      const box = await page.getByRole('button', { name: 'Play here' }).first().boundingBox();
      expect(box?.height).toBe(hasTouch ? 32 : 24);
    });
  });
