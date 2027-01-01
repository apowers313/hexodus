// How large everything is, with a mouse and with a finger.
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, keepStanding, test } from './setup.ts';

const SCREENS: [path: string, state: string][] = [
  ['/', 'lying'],
  ['/', 'stopped'],
  ['/camera', 'lying'],
  ['/servos/gripper', 'lying'],
  ['/servos', 'lying'],
  ['/lidar', 'lying'],
  ['/sensors', 'lying'],
  ['/computer', 'lying'],
  ['/media', 'media'],
  ['/logs/faults', 'hot'],
  ['/logs/all', 'stopped'],
  ...['check', 'servos', 'rules', 'robot', 'sounds', 'update', 'network', 'password', 'key', 'computer', 'level'].map(
    (tab): [string, string] => [`/settings/${tab}`, 'lying'],
  ),
];

test.describe('with a finger', () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });
  for (const [path, state] of SCREENS)
    test(`${path}, ${state}: 44 under every finger, upright and lying`, async ({ page, open }) => {
      await open(path, state);
      await page.waitForTimeout(300);
      for (const [width, height] of [[390, 844], [844, 390], [1024, 768]] as const) {
        await page.setViewportSize({ width, height });
        await page.waitForTimeout(150);
        expect.soft(await page.evaluate(faultsOfLayout, { zoomed: true, signIn: false }), `${width} x ${height}`).toEqual([]);
      }
    }); // prettier-ignore
});

test.describe('Drive with a finger', () => {
  test.use({ hasTouch: true, viewport: { width: 844, height: 390 } });
  const WINDOWS = [[844, 390], [390, 844], [390, 664], [360, 640], [320, 568], [667, 375], [1024, 768], [768, 1024]] as const;
  for (const controls of ['joysticks', 'keyboard'] as const)
    for (const state of ['lying', 'standing', 'stopped', 'other'])
      test(`${controls}, ${state}: everything fits in every window, with each group open`, async ({ page, open }) => {
        await open('/drive', state, { controls });
        if (state === 'standing') await keepStanding(page);
        for (const [width, height] of WINDOWS) {
          await page.setViewportSize({ width, height });
          for (const tray of ['', 'Body', 'Arm']) {
            const opener = page.locator('.opener', { hasText: tray });
            if (tray && (state !== 'standing' || !(await opener.isVisible()))) continue;
            if (tray) await opener.click();
            await page.waitForTimeout(150);
            const faults = await page.evaluate(faultsOfLayout, { zoomed: false, signIn: false });
            expect.soft(faults, `${width} x ${height} ${tray}`).toEqual([]);
            const shut = page.locator('.shut').filter({ visible: true });
            if (tray && (await shut.count())) await shut.click();
          }
        }
      });
}); // prettier-ignore

test('with a mouse a list is one line a row', async ({ page, open }) => {
  const rows = (of: string) =>
    page.locator(of).evaluateAll((all) => [...new Set(all.map((e) => Math.round(e.getBoundingClientRect().height)))]);
  await open('/settings/rules', 'lying');
  await expect(page.getByRole('cell', { name: 'Lies down' }).first()).toBeVisible();
  for (const height of await rows('.t tbody tr')) expect(height).toBeLessThanOrEqual(28);
  await open('/settings/robot', 'lying');
  await page.getByText('All settings in').click();
  await expect(page.getByRole('rowheader', { name: 'speed.x' })).toBeVisible();
  for (const height of await rows('.t tbody tr')) expect(height).toBeLessThanOrEqual(28);
  await open('/settings/check', 'lying');
  await expect(page.getByText('No problems found')).toBeVisible();
  for (const height of await rows('button.line, .line')) expect(height).toBeLessThanOrEqual(30);
});

test('a press anywhere on the row of a switch turns it', async ({ page, open }) => {
  await open('/settings/computer', 'lying');
  const sound = page.getByRole('switch', { name: 'More contrast' });
  await expect(sound).not.toBeChecked();
  await page.getByText('More contrast', { exact: true }).click();
  await expect(sound).toBeChecked();
});
