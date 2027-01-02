// What a person does at the simulated robot and on its page.
import { connect } from 'node:net';
import { test as base, expect, type Locator, type Page } from '@playwright/test';
import { turn } from '../browser/setup.ts';
import { type Noted, Time } from './time.ts';

export { goTo } from '../browser/setup.ts';

export const { PAGE_ADDRESS = '', PAGE_PASSWORD = '', PAGE_HAND = '' } = process.env;

/** What somebody does at the robot, or a fault: `home`, `turn lower`, `k1`, `sag limb_elbow -0.038`, `fault camera-missing`. `round` asks for it. */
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

/** The time of the test that runs now. */
let time: Time;
export const apart = (run: () => Promise<unknown>, busy?: boolean) => time.apart(run, busy);

export async function enter(page: Page) {
  await time.join(page);
  await page.addInitScript(() => {
    localStorage.setItem('told', 'yes');
    if (!localStorage.getItem('controls')) localStorage.setItem('controls', 'keyboard');
    // the round of the robot that the page was told last, and has looked at
    window.WebSocket = class extends WebSocket {
      constructor(...given: ConstructorParameters<typeof WebSocket>) {
        const to = new URL(given[0], location.href);
        const name = crypto.getRandomValues(new Uint32Array(4)).join('-');
        const isLive = to.pathname.endsWith('/live');
        if (isLive) to.searchParams.set('line', name);
        super(to, given[1]);
        if (!isLive) return;
        const line = { name, socket: this, sent: 0, got: 0 };
        Object.assign(window, { line, round: undefined });
        const send = this.send.bind(this);
        this.send = (data) => {
          if (this.readyState === WebSocket.OPEN) line.sent += 1;
          send(data);
        };
        this.addEventListener('message', ({ data }) => {
          line.got += 1;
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
}
/** Every note that the page has shown since it was opened: each stands there for a moment only. */
export const notes = (page: Page) => page.evaluate(() => (window as unknown as Noted).notes);
/**
 * Until the page shows the robot as it is now. Opening the 3D robot keeps the page busy, on a slow computer for seconds.
 * The reports of the robot wait meanwhile, and what is pressed right after that says "seen" of an old one: the robot
 * refuses it.
 */
async function fresh(page: Page) {
  const none = page.getByText("This browser can't display the 3D model."); // Firefox without a display
  const closed = page.locator('.panchip[data-panel=robot]'); // a closed panel draws nothing
  await expect(page.locator('canvas').or(none).or(closed).first()).toBeVisible();
  const now = Number(await atRobot('round'));
  await expect.poll(() => page.evaluate(() => (window as unknown as Noted).round ?? 0)).toBeGreaterThan(now);
}
/** One press, and what comes of it. A note says why nothing does, and ends the test. Returns how many notes stood before. */
export async function presses(page: Page, press: () => Promise<void>, shown: RegExp) {
  await expect(page.locator('.toast')).toHaveCount(0); // the same note twice would look like one
  await fresh(page);
  const { length } = await notes(page);
  await press();
  const happened = async () => shown.test((await state(page).textContent()) ?? '');
  await expect.poll(async () => (await happened()) || (await notes(page)).length > length).toBe(true);
  expect((await notes(page)).slice(length)).toEqual([]);
  return length;
}
export const stand = (page: Page) => presses(page, () => turn(page, 'Stand up'), /^Standing$/);
export const lie = (page: Page) => presses(page, () => turn(page, 'Lie down'), /Motors off/);
/** A page that has signed in to the robot, which lies where it began: one fault fails one test, not all after it. */
export const test = base.extend<{ entered: undefined }>({
  entered: [
    async ({ page }, use) => {
      const wrong: string[] = [];
      page.on('pageerror', (error) => wrong.push(error.message));
      await atRobot('home');
      time = new Time(PAGE_HAND, PAGE_ADDRESS);
      await enter(page);
      await expect(state(page)).toContainText('Motors off');
      await use(undefined);
      await time.end();
      expect(wrong).toEqual([]);
    },
    { auto: true },
  ],
});
