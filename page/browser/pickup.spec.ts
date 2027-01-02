// Picking something up on Home: the sign in the row, the mark in the picture, and the one button that is held.
import type { Page } from '@playwright/test';
import { LENS } from '../fake/room.ts';
import { lay } from '../fake/mockup/things.ts';
import type { FakeServer } from '../fake/server.ts';
import { seenAt } from '../src/ui/take.ts';
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, glass, hide, keepStanding, middle, panelOf, pass, type Point, test } from './setup.ts';

const grab = (page: Page) => page.locator('.grab');
const bars = (page: Page) => page.locator('[data-path=mark] .bars').last();
const ordered = (server: FakeServer) => JSON.stringify(server.robot.commanded);
const looks = async (page: Page) => {
  await page.getByRole('button', { name: 'Pick up from the floor' }).click();
  await expect(grab(page)).toHaveText(/^Press on the thing/);
  await expect(page.locator('[data-path=mark] .bars')).toHaveCount(0); // no bars where nobody pressed
};
/** Where the page shows this place of the floor, so high over it. */
async function shown(page: Page, { robot }: FakeServer, ahead: number, left: number, high = 0.02): Promise<Point> {
  const seat = robot.seat(robot.info.sensors.find((s) => s.kinds.includes('color'))?.frame ?? '');
  const [u, v] = (seat && seenAt(seat, LENS, [ahead, left, high - robot.stand.height])) ?? [NaN, NaN];
  return page.locator('.cam .over').evaluate((svg: SVGSVGElement, [u, v]) => {
    const to = svg.getScreenCTM();
    const [w, h] = [svg.viewBox.baseVal.width, svg.viewBox.baseVal.height];
    const p = new DOMPoint(u * w, v * h).matrixTransform(to ?? undefined);
    return [p.x, p.y] as [number, number];
  }, [u / (2 * LENS.cx), v / (2 * LENS.cy)] as const);
} // prettier-ignore
/** Presses on this place of the floor, and the button offers to grab there. */
const marks = async (page: Page, server: FakeServer, ahead = 0.2, left = 0) => {
  await page.mouse.click(...(await shown(page, server, ahead, left)));
  await expect(bars(page)).toBeVisible();
  await expect(grab(page)).toHaveText(/^Hold to grab/);
};

test('a press on the thing, and one hold: it is taken, and put down elsewhere the same way', async ({
  page,
  open,
  server,
}) => {
  const [block] = lay(server.robot, [{ kind: 'block', at: [0.23, 0.03] }]);
  await open('/', 'standing', { controls: 'joysticks' });
  await keepStanding(page);
  await looks(page);
  await pass(1000);
  const before = ordered(server);
  await page.mouse.click(...(await shown(page, server, 0.23, 0.03)));
  await expect(page.locator('.markbead')).toBeVisible();
  await pass(500);
  expect(ordered(server)).toBe(before); // nothing moves from a press on the picture
  await page.mouse.move(...(await middle(page, 'Hold to grab')));
  await page.mouse.down();
  await expect(grab(page)).toHaveText(/^Let go/);
  await expect(page.locator('.toast')).toHaveText('Holding');
  expect(block?.taken).toBe(true);
  await page.mouse.up();
  // what it holds does not fall by a tap beside the button
  const sign = page.locator('.tools').getByRole('button', { name: 'Holding' });
  await expect(sign).toHaveAttribute('aria-disabled', 'true');
  await sign.click({ force: true });
  await expect(page.locator('.toast')).toHaveText(/^Holding something/);
  await pass(1000);
  expect(block?.taken).toBe(true);
  await expect(grab(page)).toHaveText(/^Hold to put down/);
  await page.mouse.click(...(await shown(page, server, 0.2, -0.04)));
  await page.mouse.move(...(await middle(page, 'Hold to put down')));
  await page.mouse.down();
  await expect(page.locator('.toast')).toHaveText('Gripper opened. Check where it lies');
  await page.mouse.up();
  expect(block?.taken).toBe(false);
  await expect(grab(page)).toHaveText(/^Hold to look down/);
  // the same sign again: the camera looks ahead, and the picture has its place again
  await page.getByRole('button', { name: 'Look ahead again' }).click();
  await expect(grab(page)).toHaveCount(0);
  await expect(page.locator('.going')).toHaveCount(0);
});

test('with the keys: P looks at the floor, B is held, and letting go stops', async ({ page, open, server }) => {
  lay(server.robot, [{ kind: 'block', at: [0.2, 0] }]);
  await open('/', 'standing');
  await keepStanding(page);
  await page.keyboard.press('b');
  await expect(page.locator('.toast')).toHaveText('Press P first, to look at the floor');
  await page.keyboard.press('p');
  await expect(grab(page)).toHaveText(/^Press on the thing/);
  await marks(page, server);
  await page.keyboard.down('b');
  await expect(grab(page)).toHaveText(/^Going down/);
  await page.keyboard.up('b');
  await pass(700);
  const was = ordered(server);
  await pass(1500);
  expect(ordered(server)).toBe(was);
  await page.keyboard.down('b');
  await expect.poll(() => server.robot.gripped).toBe(true);
  await page.keyboard.up('b');
});

test('the round handle turns the bars, and moves nothing', async ({ page, open, server }) => {
  await open('/', 'standing', { controls: 'joysticks' });
  await keepStanding(page);
  await looks(page);
  await pass(1000);
  const at = await shown(page, server, 0.22, 0);
  await page.mouse.click(...at);
  const handle = page.locator('.markbead');
  await expect(handle).toBeVisible();
  const [before, drawn] = [ordered(server), await bars(page).getAttribute('d')];
  const box = await handle.boundingBox();
  if (!box) throw new Error('no handle');
  await page.mouse.move(box.x + 22, box.y + 22);
  await page.mouse.down();
  await page.mouse.move(at[0] + 60, at[1] + 60, { steps: 6 });
  await page.mouse.up();
  await pass(300);
  expect(await bars(page).getAttribute('d')).not.toBe(drawn);
  expect(ordered(server)).toBe(before);
  const turned = await handle.boundingBox();
  const [x, y] = [(turned?.x ?? 0) + 22 - at[0], (turned?.y ?? 0) + 22 - at[1]];
  expect(Math.abs(Math.atan2(y, x) - Math.PI / 4)).toBeLessThan(0.2); // it has gone where the hand led it
});

for (const [what, ends] of [
  ['the tab hidden', (page) => hide(page)],
  ['the window lost', (page) => page.evaluate(() => dispatchEvent(new Event('blur')))],
  ['the connection lost', (_, server) => { server.dark = true; server.cut(); }],
  ['a picture that stands still', (_, server) => server.robot.stalled.set('camera', server.robot.now)],
] as [string, (page: Page, server: FakeServer) => unknown][])
  test(`a hold ends with ${what}`, async ({ page, open, server }) => {
    await open('/', 'standing', { controls: 'joysticks' });
    await keepStanding(page);
    await looks(page);
    await marks(page, server);
    await page.mouse.move(...(await middle(page, 'Hold to grab')));
    await page.mouse.down();
    await expect(grab(page)).toHaveClass(/\bon\b/);
    await ends(page, server);
    await pass(1500);
    const was = ordered(server);
    await pass(1500);
    expect(ordered(server)).toBe(was);
    await expect(grab(page)).not.toHaveClass(/\bon\b/);
    await page.mouse.up();
  }); // prettier-ignore
test('Esc is STOP while the button is held', async ({ page, open, server }) => {
  await open('/', 'standing', { controls: 'joysticks' });
  await keepStanding(page);
  await looks(page);
  await marks(page, server);
  await page.mouse.move(...(await middle(page, 'Hold to grab')));
  await page.mouse.down();
  await expect(grab(page)).toHaveClass(/\bon\b/);
  await page.keyboard.press('Escape');
  await expect.poll(() => server.robot.status).toBe('stopped');
  await page.mouse.up();
});

test.describe('with fingers', () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });
  test('a second finger anywhere ends the hold', async ({ page, open, server, browserName }) => {
    test.skip(browserName !== 'chromium', 'the test tool gives the other browsers one finger only');
    await open('/', 'standing', { controls: 'joysticks' });
    await keepStanding(page);
    await looks(page);
    await marks(page, server);
    const finger = await glass(page);
    await finger.down(1, await middle(page, 'Hold to grab'));
    await expect(grab(page)).toHaveClass(/\bon\b/);
    await finger.down(2, [195, 120]);
    await expect(grab(page)).not.toHaveClass(/\bon\b/);
    await pass(700);
    const was = ordered(server);
    await pass(1500);
    expect(ordered(server)).toBe(was);
  });

  for (const controls of ['joysticks', 'keyboard'] as const)
    for (const large of [false, true])
      test(`one row in every window, ${controls}${large ? ', large text' : ''}`, async ({ page, open, server }) => {
        await open('/', 'standing', { controls });
        await keepStanding(page);
        if (large) await page.evaluate(() => (document.documentElement.dataset['text'] = 'large'));
        await looks(page);
        await marks(page, server);
        for (const [width, height] of [[390, 844], [390, 664], [360, 640], [320, 568], [844, 390], [667, 375], [768, 1024], [1180, 820]] as const) {
          await page.setViewportSize({ width, height });
          await pass(300);
          const faults = () => page.evaluate(faultsOfLayout, { zoomed: false, signIn: false });
          await expect.poll(faults, `${width} x ${height}`).toEqual([]);
          const row = await page.locator('.tools').evaluate((tools) => {
            const all = [...tools.querySelectorAll('button')].filter((b) => b.getClientRects().length).map((b) => ({ held: b.matches('.grab'), ...(b.getBoundingClientRect().toJSON() as { left: number; right: number; top: number }) }));
            const at = all.findIndex((b) => b.held);
            return {
              rows: new Set(all.map((b) => Math.round(b.top))).size,
              left: Math.min(...all.map((b) => b.left)),
              right: Math.max(...all.map((b) => b.right)),
              apart: (all[at]?.left ?? 0) - (all[at - 1]?.right ?? 0),
              signs: all.length,
              floor: (document.querySelector('.cam .over')?.getBoundingClientRect().bottom ?? 0) - (all[0]?.top ?? 0),
            };
          });
          expect(row.rows, `${width}`).toBe(1);
          expect(row.left, `${width}`).toBeGreaterThanOrEqual(0);
          expect(row.right, `${width}`).toBeLessThanOrEqual(width);
          expect(row.apart, `${width}`).toBeGreaterThanOrEqual(12);
          expect(row.signs).toBeGreaterThanOrEqual(4); // gripper, picking up, the held button, more
          expect(row.floor, `${width}`).toBeLessThanOrEqual(0); // the whole picture stands above the row
        }
      }); // prettier-ignore
  test('the panel of the arm opens the gripper on purpose', async ({ page, open, server }) => {
    lay(server.robot, [{ kind: 'block', at: [0.2, 0] }]);
    await open('/', 'standing', { controls: 'joysticks' });
    await keepStanding(page);
    await looks(page);
    await marks(page, server);
    await page.mouse.move(...(await middle(page, 'Hold to grab')));
    await page.mouse.down();
    await expect.poll(() => server.robot.gripped).toBe(true);
    await page.mouse.up();
    await panelOf(page, 'Arm and gripper');
    await page.getByRole('button', { name: 'Open gripper', exact: true }).click();
    await expect.poll(() => server.robot.gripped).toBe(false);
  });
  test('a double tap on the sign does not press what slides under the finger', async ({ page, open, server }) => {
    await open('/', 'standing', { controls: 'joysticks' });
    await keepStanding(page);
    await looks(page);
    await pass(1000);
    const at = await middle(page, 'Look ahead again');
    await page.mouse.click(...at);
    await expect(grab(page)).toHaveCount(0);
    await page.mouse.click(...at);
    await page.mouse.click(...(await middle(page, 'Lie down')));
    await pass(1000);
    expect(server.robot.status).not.toBe('lying_down');
    expect(server.robot.state().posture).toBe('standing');
  });
});
