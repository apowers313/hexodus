// What a person does at the simulated robot and on its page.
import { connect } from 'node:net';
import { test as base, expect, type Locator, type Page } from '@playwright/test';
import { turn } from '../browser/setup.ts';

export { goTo } from '../browser/setup.ts';

export const { PAGE_ADDRESS = '', PAGE_PASSWORD = '', PAGE_HAND = '' } = process.env;

/** What somebody does at the robot, or a fault: `home`, `turn lower`, `k1`, `fault camera-missing`. `round` asks for it. */
export const atRobot = (line: string) =>
  new Promise<string>((done, failed) => {
    const socket = connect(PAGE_HAND, () => socket.write(`${line}\n`));
    socket.once('data', (answer) => {
      socket.end();
      done(answer.toString().trim());
    });
    socket.once('error', failed);
  });
export const button = (page: Page, name: string | RegExp) => page.getByRole('button', { name, exact: true });
export const state = (page: Page): Locator => page.locator('.bar .st strong');

export async function enter(page: Page) {
  await page.addInitScript(() => {
    localStorage.setItem('told', 'yes');
    if (!localStorage.getItem('controls')) localStorage.setItem('controls', 'keyboard');
    // the round of the robot that the page was told last, and has looked at
    window.WebSocket = class extends WebSocket {
      constructor(...given: ConstructorParameters<typeof WebSocket>) {
        super(...given);
        this.addEventListener('message', ({ data }) => {
          const { t, round } = JSON.parse(typeof data === 'string' ? data : '{}') as { t?: string; round?: number };
          if (t === 'state') Object.assign(window, { round });
        });
      }
    };
    const notes: string[] = [];
    Object.assign(window, { notes });
    let last: Element | null = null;
    new MutationObserver(() => {
      const note = document.querySelector('.toast');
      if (note?.textContent && (note !== last || note.textContent !== notes.at(-1))) notes.push(note.textContent);
      last = note;
    }).observe(document, { subtree: true, childList: true, characterData: true });
  });
  await page.goto(PAGE_ADDRESS);
  await page.getByLabel('Password').fill(PAGE_PASSWORD);
  await page.keyboard.press('Enter');
  await button(page, 'Continue').click();
  await expect(state(page)).toContainText('Motors off');
}
/** Every note that the page has shown since it was opened: each stands there for a moment only. */
export const notes = (page: Page) => page.evaluate(() => (window as unknown as { notes: string[] }).notes);
/**
 * Until the page shows the robot as it is now. Opening the 3D robot keeps the page busy, on a slow computer for seconds.
 * The reports of the robot wait meanwhile, and what is pressed right after that says "seen" of an old one: the robot
 * refuses it.
 */
export async function fresh(page: Page) {
  await expect(page.locator('canvas')).toBeVisible();
  const now = Number(await atRobot('round'));
  await expect.poll(() => page.evaluate(() => (window as unknown as { round: number }).round)).toBeGreaterThan(now);
}
export async function stand(page: Page) {
  await fresh(page);
  await turn(page, 'Stand up');
  await expect(state(page)).toHaveText('Standing');
}
export async function lie(page: Page) {
  await fresh(page);
  await turn(page, 'Lie down');
  await expect(state(page)).toContainText('Motors off');
}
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
