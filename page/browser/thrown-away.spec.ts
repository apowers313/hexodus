// A drawing that React begins and throws away. By itself in a file: it reads and changes the clock of the page.
import { expect, keepStanding, test } from './setup.ts';

test('a camera that stalls ends a walk also when React throws away the drawing that noticed it', async ({
  page,
  open,
  server,
}) => {
  // Home reads the age of the picture while it is drawn. After each drawing the panels are measured, and often React then
  // draws Home once more and throws that away, because nothing has changed. Here the clock goes on only in such drawings,
  // so it is always one of them in which the picture becomes too old. By itself it is one now and then, mostly in Firefox.
  const { robot } = server;
  await open('/', 'standing');
  await keepStanding(page);
  await page.evaluate(() => {
    const [clock, style] = [performance.now.bind(performance), window.getComputedStyle.bind(window)];
    let [now, more]: [number | undefined, number] = [undefined, 0];
    performance.now = () => (now === undefined ? clock() : now + more);
    window.getComputedStyle = (el, pseudo) => {
      if (now !== undefined && el.classList.contains('dash')) {
        more = 50;
        queueMicrotask(() => (more = 0)); // the drawing that may be thrown away comes before this
      }
      return style(el, pseudo);
    };
    const read = Object.getOwnPropertyDescriptor(Storage.prototype, 'getItem')?.value as Storage['getItem'];
    Storage.prototype.getItem = function (this: Storage, key) {
      // Home is being drawn
      if (key === 'walkJoystick') [now, more] = [now === undefined ? now : now + more, 0];
      return Reflect.apply(read, this, [key]);
    };
    Object.assign(window, { freeze: () => (now = clock()) });
  });
  await expect(page.locator('.cam img')).toBeVisible();
  await page.keyboard.down('w');
  await expect.poll(() => robot.status).toBe('moving');
  await page.evaluate(() => (window as unknown as { freeze: () => void }).freeze());
  robot.stalled.set('camera', robot.now);
  await expect(page.getByText(/Video paused. Last/)).toBeVisible();
  await expect.poll(() => robot.status).toBe('ready');
  await page.keyboard.up('w');
});
