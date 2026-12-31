// A test gets a fake robot of its own, served with the built page as the real robot serves it.
import { test as base, expect, type Page } from '@playwright/test';
import { SCENARIOS } from '../fake/scenarios.ts';
import { FakeServer } from '../fake/server.ts';

export { expect };
interface Place {
  server: FakeServer;
  /** opens a screen with the robot in a situation, known to this browser unless `first` */
  open: (path?: string, state?: string, options?: { first?: boolean }) => Promise<void>;
}
interface Options {
  folder: string;
}
async function serve(folder: string): Promise<FakeServer> {
  for (;;) {
    try {
      return await new FakeServer(new URL(folder, import.meta.url), { open: true }).listen(
        9000 + Math.floor(Math.random() * 1000),
      );
    } catch (error) {
      if ((error as { code?: string }).code !== 'EADDRINUSE') throw error;
    }
  }
}
export const test = base.extend<Place & Options>({
  folder: ['../../robots/rospider/', { option: true }],
  server: async ({ folder }, use) => {
    const server = await serve(folder);
    await use(server);
    await server.close();
  },
  open: async ({ page, server }, use) => {
    const wrong: string[] = [];
    page.on('pageerror', (error) => wrong.push(error.message));
    page.on('console', (message) => {
      // a robot that does not answer is a situation of some tests, and the browser reports it by itself
      if (
        message.type() === 'error' &&
        !/Failed to load|WebSocket|can.t establish|connection|Cross-Origin|access control/i.test(message.text())
      )
        wrong.push(message.text());
    });
    page.on('request', (request) => {
      const url = request.url();
      if (!url.startsWith(server.url) && !url.startsWith('blob:')) wrong.push(`asks another address: ${url}`);
    });
    await use(async (path = '/', state = 'lying', { first = false } = {}) => {
      const scenario = SCENARIOS[state];
      if (!scenario) throw new Error(`no state ${state}`);
      scenario(server);
      if (first) server.open = false;
      else
        await page.addInitScript((name) => {
          localStorage.setItem(`used ${name}`, 'yes');
          localStorage.setItem('told', 'yes');
        }, server.robot.info.name);
      await page.goto(server.url + path);
      if (!first) await expect(page.locator('.bar .item').filter({ visible: true }).first()).toBeVisible();
    });
    expect(wrong).toEqual([]);
  },
});
/** What the browser does when another tab is in front. */
export const hide = (page: Page) =>
  page.evaluate(() => {
    Object.defineProperty(document, 'hidden', { value: true, configurable: true });
    document.dispatchEvent(new Event('visibilitychange'));
  });
export const keepStanding = async (page: Page) => {
  await page.getByRole('button', { name: 'Keep standing' }).click();
  await expect(page.locator('.bar')).toContainText('Standing');
  await expect(page.getByRole('button', { name: 'Keep standing' })).toHaveCount(0);
};
/** The middle of an element, for the mouse. */
export async function middle(page: Page, name: string): Promise<[number, number]> {
  const box = await page.getByRole('button', { name, exact: true }).boundingBox();
  if (!box) throw new Error(`${name} is not there`);
  return [box.x + box.width / 2, box.y + box.height / 2];
}
export const holdMouse = async (page: Page, name: string) => {
  await page.mouse.move(...(await middle(page, name)));
  await page.mouse.down();
};
/** From now on notes whether the page ever shows this text. The function returned tells it. */
export async function shows(page: Page, text: string): Promise<() => Promise<boolean>> {
  await page.evaluate((wanted) => {
    new MutationObserver(() => {
      if (document.body.innerText.includes(wanted)) document.body.dataset[btoa(wanted).replace(/\W/g, '')] = 'seen';
    }).observe(document.body, { subtree: true, childList: true, characterData: true });
  }, text);
  return () => page.evaluate((w) => btoa(w).replace(/\W/g, '') in document.body.dataset, text);
}
/** Presses a "Hold to ..." button until it acts. */
export const hold = async (page: Page, name: string) => {
  await holdMouse(page, name);
  await page.waitForTimeout(1150);
  await page.mouse.up();
};
