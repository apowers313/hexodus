// Chromium as a person has it. Playwright tells every page that it is seen, always, so there no page is ever hidden,
// frozen or thrown out of memory. Here the browser is started and spoken to without it.
import { type ChildProcess, spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createInterface } from 'node:readline';
import { chromium } from '@playwright/test';
import { WebSocket } from 'ws';

type Answer = Record<string, unknown>;
export interface Tab {
  id: string;
  send: (method: string, params?: object) => Promise<Answer>;
  /** the value of an expression in the page; a promise is waited for */
  value: (expression: string) => Promise<unknown>;
  leave: () => Promise<unknown>;
}

export class PlainChrome {
  private readonly socket: WebSocket;
  private readonly process: ChildProcess;
  private readonly folder: string;
  private readonly waiting = new Map<number, { done: (answer: Answer) => void; failed: (why: Error) => void }>();
  private last = 0;

  private constructor(process: ChildProcess, folder: string, socket: WebSocket) {
    this.process = process;
    this.folder = folder;
    this.socket = socket;
    socket.on('message', (data: Buffer) => {
      const { id, result, error } = JSON.parse(data.toString()) as {
        id?: number;
        result?: Answer;
        error?: { message: string };
      };
      const one = this.waiting.get(id ?? 0);
      this.waiting.delete(id ?? 0);
      if (error) one?.failed(new Error(error.message));
      else one?.done(result ?? {});
    });
  }
  static async start(): Promise<PlainChrome> {
    const folder = mkdtempSync(join(tmpdir(), 'plain-chrome-'));
    // an extension may throw tabs out of memory; it has nothing in it, and is spoken to from here
    const extension = join(folder, 'extension');
    mkdirSync(extension);
    const manifest = {
      manifest_version: 3,
      name: 'Tabs',
      version: '1',
      permissions: ['tabs'],
      host_permissions: ['http://127.0.0.1/*'],
    };
    writeFileSync(join(extension, 'page.html'), '');
    writeFileSync(join(extension, 'manifest.json'), JSON.stringify(manifest));
    const args = [
      '--headless',
      '--no-sandbox',
      '--no-first-run',
      `--disable-extensions-except=${extension}`,
      `--load-extension=${extension}`,
      '--remote-debugging-port=0',
      `--user-data-dir=${folder}`,
    ];
    const process = spawn(chromium.executablePath(), [...args, 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'] });
    const address = await new Promise<string>((found) => {
      // read to the end: a browser that cannot write its log stands still
      createInterface({ input: process.stderr }).on('line', (line) => {
        const [, at] = /DevTools listening on (\S+)/.exec(line) ?? [];
        if (at) found(at);
      });
    });
    const socket = new WebSocket(address);
    await new Promise((done, failed) => socket.once('open', done).once('error', failed));
    return new PlainChrome(process, folder, socket);
  }
  async close() {
    const gone = new Promise((done) => this.process.once('exit', done));
    await this.send('Browser.close');
    await gone;
    rmSync(this.folder, { recursive: true, force: true, maxRetries: 20, retryDelay: 200 });
  }
  send(method: string, params: object = {}, sessionId?: string): Promise<Answer> {
    const id = ++this.last;
    return new Promise((done, failed) => {
      this.waiting.set(id, { done, failed });
      this.socket.send(JSON.stringify({ id, method, params, ...(sessionId && { sessionId }) }));
    });
  }
  /** A new tab, in front of the others. */
  async open(url: string): Promise<Tab> {
    const tab = await this.enter(
      (await this.send('Target.createTarget', { url: 'about:blank' }))['targetId'] as string,
    );
    await tab.send('Page.navigate', { url });
    // a question asked while the page changes its process is never answered, so it is asked again
    const loaded = `${new URL(url).href}complete`;
    const later = () => new Promise<void>((done) => setTimeout(done, 200));
    while ((await Promise.race([tab.value('location.href + document.readyState'), later()])) !== loaded) await later();
    return tab;
  }
  async enter(id: string): Promise<Tab> {
    const { sessionId } = (await this.send('Target.attachToTarget', { targetId: id, flatten: true })) as {
      sessionId: string;
    };
    const send = (method: string, params?: object) => this.send(method, params, sessionId);
    return {
      id,
      send,
      value: async (expression) => {
        const answer = await send('Runtime.evaluate', {
          expression,
          awaitPromise: true,
          returnByValue: true,
          userGesture: true,
        });
        if (answer['exceptionDetails']) throw new Error(JSON.stringify(answer['exceptionDetails']));
        return (answer['result'] as { value: unknown }).value;
      },
      leave: () => this.send('Target.detachFromTarget', { sessionId }),
    };
  }
  /** Throws a tab out of memory, as the browser does when memory is short. */
  async discard(url: string) {
    // a page of the extension, not a worker: the browser ends a worker that had nothing to do for 30 seconds
    const hash = createHash('sha256').update(join(this.folder, 'extension')).digest('hex').slice(0, 32);
    const name = hash.replace(/./g, (digit) => String.fromCharCode(97 + parseInt(digit, 16)));
    const { value } = await this.open(`chrome-extension://${name}/page.html`);
    const done = await value(
      `chrome.tabs.query({}).then((all) => chrome.tabs.discard(all.find((t) => t.url === ${JSON.stringify(url)}).id)).then((t) => t?.discarded)`,
    );
    if (!done) throw new Error(`the tab with ${url} was not thrown out`);
  }
  async targets(): Promise<{ targetId: string; url: string }[]> {
    const { targetInfos } = (await this.send('Target.getTargets')) as {
      targetInfos: { targetId: string; url: string; type: string }[];
    };
    return targetInfos.filter(({ type }) => type === 'page');
  }
}
