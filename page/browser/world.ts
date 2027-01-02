// The time of a test: one clock for the pages and the robot. It stands still while the test does something, and goes on
// only while the test waits, in small steps. Before each step everything has arrived that is on its way between a page
// and the robot. So a silence, a delay or a late browser is there only when a test makes it, on a slow computer as well.
import { type BrowserContext, expect, type Page } from '@playwright/test';
import { Clock } from '../fake/clock.ts';
import type { FakeServer } from '../fake/server.ts';

const STEP = 50;
/** After so much of its own time a wait gives up. */
const PATIENCE = 120_000;

/** The checks of Playwright that wait, each made only once. */
export const once = expect.configure({ timeout: 1 });

interface Line {
  name: string;
  state: number;
  sent: number;
  got: number;
}
interface Look {
  /** requests, pictures and the document itself: how many of them are still on their way */
  coming: number;
  lines: Line[];
}
type Watched = Window & { look?: () => Promise<Look> };

/** Runs in each page before its own program: counts what the page sends and gets. */
function watch() {
  const lines: { name: string; socket: WebSocket; sent: number; got: number }[] = [];
  const Native = window.WebSocket;
  window.WebSocket = class extends Native {
    private readonly line: (typeof lines)[number];
    constructor(address: string | URL) {
      const to = new URL(address, location.href);
      const name = crypto.getRandomValues(new Uint32Array(4)).join('-');
      to.searchParams.set('line', name);
      super(to);
      this.line = { name, socket: this, sent: 0, got: 0 };
      lines.push(this.line);
      this.addEventListener('message', () => (this.line.got += 1));
    }
    override send(data: string) {
      if (this.readyState === Native.OPEN) this.line.sent += 1;
      super.send(data);
    }
  };
  let asked = 0;
  const fetch = window.fetch.bind(window);
  window.fetch = async (...args) => {
    asked += 1;
    try {
      const answer = await fetch(...args);
      const whole = answer.clone().arrayBuffer();
      void whole.catch(() => undefined).then(() => (asked -= 1));
      return answer;
    } catch (error) {
      asked -= 1;
      throw error;
    }
  };
  (window as Watched).look = async () => {
    // what only glides to its place is there at once: the browser moves it by a clock that nobody can turn
    for (const one of document.getAnimations())
      if (Number.isFinite(one.effect?.getComputedTiming().endTime)) one.finish();
    // what the page has begun to draw is drawn
    for (let i = 0; i < 2; i++)
      await new Promise((done) => {
        const { port1, port2 } = new MessageChannel();
        port1.onmessage = done;
        port2.postMessage(0);
      });
    const pictures = [...document.images].filter((i) => !i.complete && i.loading !== 'lazy').length;
    return {
      coming: asked + pictures + Number(document.readyState !== 'complete'),
      lines: lines.map(({ name, socket, sent, got }) => ({ name, state: socket.readyState, sent, got })),
    };
  };
}

export class World {
  readonly clock = new Clock(Date.UTC(2027, 0, 2, 12));
  readonly servers = new Set<FakeServer>();
  private readonly contexts: BrowserContext[] = [];

  /** The pages of this window take part. Before the first of them is opened. */
  async join(context: BrowserContext) {
    await context.clock.pauseAt(this.clock.date());
    await context.addInitScript(watch);
    this.contexts.push(context);
  }
  /** Until everything that was sent has arrived, and is drawn. */
  async settle() {
    // In between this process takes in what else has happened: that a page is gone, or that the tests are to end.
    while (!(await this.isSettled())) await new Promise((done) => setImmediate(done));
  }
  private async isSettled() {
    const pages = this.contexts.flatMap((c) => c.pages());
    // a page that is just being replaced gives no answer
    const look = (page: Page) =>
      page.evaluate(() => (window as Watched).look?.() ?? { coming: 0, lines: [] }).catch(() => undefined);
    const looks = await Promise.all(
      pages.map(async (page) => (await look(page)) ?? (page.isClosed() ? [] : undefined)),
    );
    if (looks.includes(undefined)) return false;
    const all = looks.flatMap((l) => l ?? []);
    const servers = [...this.servers];
    const sum = (list: number[]) => list.reduce((a, b) => a + b, 0);
    const waiting = sum(servers.map((s) => s.waiting.size));
    if (sum(servers.map((s) => s.busy.size)) > waiting || sum(all.map((l) => l.coming)) > waiting) return false;
    const ours = all.flatMap((l) => l.lines).filter((l) => l.state !== WebSocket.CLOSED);
    const theirs = new Map(servers.flatMap((s) => [...s.lines]));
    return (
      ours.length === theirs.size &&
      ours.every(({ name, state, sent, got }) => {
        const line = theirs.get(name);
        return state === WebSocket.OPEN && line?.got === sent && line.sent === got;
      })
    );
  }
  private async step(ms: number) {
    await this.settle();
    for (const context of this.contexts) await context.clock.runFor(ms);
    await this.settle();
    this.clock.go(ms);
  }
  /** Time goes on, for the pages and the robot. */
  async pass(ms: number) {
    for (let left = ms; left > 0; left -= STEP) await this.step(Math.min(STEP, left));
    await this.settle();
  }
  /** Time goes on until the check says nothing against it. */
  async until<T>(check: () => T | Promise<T>): Promise<T> {
    for (let waited = 0; ; waited += STEP) {
      await this.settle();
      try {
        return await check();
      } catch (error) {
        if (waited >= PATIENCE) throw error;
      }
      await this.step(STEP);
    }
  }
}
