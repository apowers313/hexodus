// One time for the browser and the simulated robot. The page judges the connection, and the robot the orders, by how long the
// other was silent. On a busy computer each of them is late in its own way, and both would rightly end a movement. So the
// time goes on in small steps, for both, and only when what the robot said has arrived.
import { connect, type Socket } from 'node:net';
import type { Page } from '@playwright/test';

const STEP = 50; // milliseconds
const BEHIND = 10; // rounds that the page may be behind the robot: a third of a second, and it is told three times as often

/** What `enter` in hands.ts notes in the page. */
export type Noted = Window & { round?: number; line?: WebSocket; notes: string[] };

export class Time {
  private readonly pages = new Set<Page>();
  private over = false;
  private alone = false;
  private busy = false;
  private leave: () => void = () => undefined;
  private readonly socket: Socket;
  private readonly going: Promise<void>;
  private readonly round: () => Promise<number>;
  constructor(hand: string, round: () => Promise<number>) {
    this.round = round;
    this.socket = connect(hand, () => this.socket.write('time\n'));
    this.going = this.go();
  }
  /** Before the page is opened. */
  async join(page: Page) {
    await page.context().clock.pauseAt(Date.UTC(2027, 0, 2, 12));
    this.pages.add(page);
    page.once('close', () => this.pages.delete(page));
  }
  /** Time goes on though the page hears nothing: a gap in the connection, or a page so `busy` that it does nothing. */
  async apart(run: () => Promise<unknown>, busy = false) {
    [this.alone, this.busy] = [true, busy];
    this.leave();
    await run();
    [this.alone, this.busy] = [false, false];
  }
  async end() {
    this.over = true;
    this.leave();
    await this.going;
    this.socket.destroy();
  }
  private async go() {
    await this.answer(); // from here on it stands still
    let missed = 0;
    while (!this.over) {
      this.socket.write(`${STEP}\n`);
      await this.answer();
      if (this.busy) {
        missed += STEP;
        continue;
      }
      const left = new Promise<void>((done) => (this.leave = done));
      const run = Promise.all([...this.pages].map((page) => this.follow(page, missed)));
      missed = 0;
      await Promise.race([run, left]);
    }
  }
  private answer() {
    return new Promise((done) => this.socket.once('data', done));
  }
  private async follow(page: Page, missed: number) {
    const now = await this.round();
    // a page that is just being replaced gives no answer, and waits for nothing
    const { clock } = page.context();
    await (missed ? clock.fastForward(missed) : clock.runFor(STEP)).catch(() => undefined);
    const behind = () =>
      page
        .evaluate(() => {
          const { round = Infinity, line } = window as unknown as Noted;
          return line?.readyState === WebSocket.OPEN ? { round, unsent: line.bufferedAmount } : undefined;
        })
        .then((it) => it !== undefined && (it.round < now - BEHIND || it.unsent > 0))
        .catch(() => false);
    for (let late = true; late && !this.over && !this.alone;) late = await behind();
  }
}
