// One time for the browser and the simulated robot. The page judges the connection, and the robot the orders, by how long the
// other was silent. On a busy computer each of them is late in its own way, and both would rightly end a movement. So the
// time goes on in small steps, for both, and only when all that one has said to the other has arrived.
import { connect, type Socket } from 'node:net';
import type { Page } from '@playwright/test';

const STEP = 50; // milliseconds

/** What `enter` in hands.ts notes in the page. `line`: how many messages it has sent and got on its line to the robot. */
export type Noted = Window & {
  round?: number;
  line?: { name: string; socket: WebSocket; sent: number; got: number };
  notes: string[];
};

export class Time {
  private readonly pages = new Set<Page>();
  private over = false;
  private alone = false;
  private busy = false;
  private leave: () => void = () => undefined;
  private readonly socket: Socket;
  private readonly going: Promise<void>;
  private readonly address: string;
  constructor(hand: string, address: string) {
    this.address = address;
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
    // a page that is just being replaced gives no answer, and waits for nothing
    const { clock } = page.context();
    await (missed ? clock.fastForward(missed) : clock.runFor(STEP)).catch(() => undefined);
    for (let late = true; late && !this.over && !this.alone;) late = await this.isLate(page).catch(() => false);
  }
  /** Something is on its way. What has arrived is asked at the robot: a browser may be wrong, see counted.py. */
  private async isLate(page: Page) {
    const ours = await page.evaluate(() => {
      const { line } = window as unknown as Noted;
      return line?.socket.readyState === WebSocket.OPEN && { name: line.name, sent: line.sent, got: line.got };
    });
    if (!ours) return false;
    const lines = (await (await fetch(`${this.address}/counted`)).json()) as Record<
      string,
      { sent: number; got: number }
    >;
    const theirs = lines[ours.name]; // none: the robot has just ended it
    return theirs !== undefined && (theirs.got !== ours.sent || theirs.sent !== ours.got);
  }
}
