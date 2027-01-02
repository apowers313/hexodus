// What a person does at the simulated robot and on its page.
import { connect } from 'node:net';
import { test as base, expect, type Locator, type Page } from '@playwright/test';
import { turn } from '../browser/setup.ts';

export { goTo } from '../browser/setup.ts';

export const { PAGE_ADDRESS = '', PAGE_PASSWORD = '', PAGE_HAND = '' } = process.env;

/** What somebody does at the robot, or a fault: `home`, `turn lower`, `k1`, `fault camera-missing`. */
export const atRobot = (line: string) =>
  new Promise<void>((done, failed) => {
    const socket = connect(PAGE_HAND, () => socket.write(`${line}\n`));
    socket.once('data', () => {
      socket.end();
      done();
    });
    socket.once('error', failed);
  });
export const button = (page: Page, name: string | RegExp) => page.getByRole('button', { name, exact: true });
export const state = (page: Page): Locator => page.locator('.bar .st strong');

export async function enter(page: Page) {
  await page.addInitScript(() => {
    localStorage.setItem('told', 'yes');
    if (!localStorage.getItem('controls')) localStorage.setItem('controls', 'keyboard');
  });
  await page.goto(PAGE_ADDRESS);
  await page.getByLabel('Password').fill(PAGE_PASSWORD);
  await page.keyboard.press('Enter');
  await button(page, 'Continue').click();
  await expect(state(page)).toContainText('Motors off');
}
/** Presses again when it is told so: an order is refused while the connection is slow, or from a page that showed the robot as it was too long ago. */
async function ask(page: Page, what: 'Stand up' | 'Lie down', end: RegExp) {
  const late = page.locator('.toast', {
    hasText: /^(The command reached the robot too late|Connection too slow to drive)/,
  });
  for (;;) {
    await turn(page, what);
    await expect(state(page).filter({ hasText: end }).or(late).first()).toBeVisible();
    if (!(await late.isVisible())) return;
    await expect(late).toBeHidden();
  }
}
export const stand = (page: Page) => ask(page, 'Stand up', /^Standing$/);
export const lie = (page: Page) => ask(page, 'Lie down', /Motors off/);
/** A page that has signed in to the robot, which lies where it began: one fault fails one test, not all after it. */
export const test = base.extend<{ entered: undefined }>({
  entered: [
    async ({ page }, use) => {
      const wrong: string[] = [];
      page.on('pageerror', (error) => wrong.push(error.message));
      await atRobot('home');
      await enter(page);
      await use(undefined);
      expect(wrong).toEqual([]);
    },
    { auto: true },
  ],
});
