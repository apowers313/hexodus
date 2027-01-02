// The page as an app of this computer: installed, opened while the robot is off, stopped and woken by the browser.
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readdirSync, readFileSync } from 'node:fs';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { Page } from '@playwright/test';
import type { FakeServer } from '../fake/server.ts';
import { PASSWORD } from '../fake/server.ts';
import { PlainChrome, type Tab } from './plain-chrome.ts';
import { expect, keepStanding, plays, serve, test as base } from './setup.ts';

const test = base.extend<{ chrome: PlainChrome }>({
  chrome: async ({}, use) => {
    const chrome = await PlainChrome.start();
    await use(chrome);
    await chrome.close();
  },
});
test.use({
  serviceWorkers: 'allow',
});

const dist = (name: string) => readFileSync(new URL(`../dist/${name}`, import.meta.url), 'utf8');
const offPage = (page: Page) => page.getByRole('heading', { name: 'does not answer. Is it switched on?' });
const known = (page: Page, server: FakeServer) =>
  page.addInitScript((name) => {
    localStorage.setItem(`used ${name}`, 'yes');
    localStorage.setItem('told', 'yes');
  }, server.robot.info.name);
/** Until the worker answers for this address. */
const workerReady = (page: Page) => page.evaluate(() => navigator.serviceWorker.ready.then((r) => r.active?.scriptURL));
const registrations = (page: Page) =>
  page.evaluate(() => navigator.serviceWorker.getRegistrations().then((all) => all.length));

test('has all that a browser needs to install it, without a sign-in', async ({ page, server, browserName }) => {
  server.open = false;
  await page.goto(server.url);
  const manifest = await page.evaluate(async () => {
    const address = document.querySelector<HTMLLinkElement>('link[rel="manifest"]')?.href ?? '';
    const answer = await fetch(address);
    return { type: answer.headers.get('content-type'), ...((await answer.json()) as Record<string, unknown>) };
  });
  const { name } = server.robot.info;
  expect(manifest).toMatchObject({ type: 'application/manifest+json', id: '/', start_url: '/', scope: '/' });
  expect(manifest).toMatchObject({ name, short_name: name, display: 'standalone' });
  const icons = [
    ...(manifest as unknown as { icons: { src: string; sizes: string }[] }).icons,
    { src: '/apple-touch-icon.png', sizes: '180x180' },
  ];
  for (const { src, sizes } of icons) {
    const width = await page.evaluate(async (address) => {
      const image = new Image();
      image.src = address;
      await image.decode();
      return image.naturalWidth;
    }, src);
    if (sizes !== 'any') expect(`${width}x${width}`).toBe(sizes);
  }
  if (browserName !== 'chromium') return;
  const cdp = await page.context().newCDPSession(page);
  // this kind of window can never install anything; there is nothing else to complain about
  const { installabilityErrors } = await cdp.send('Page.getInstallabilityErrors');
  expect(installabilityErrors.filter((e) => e.errorId !== 'in-incognito')).toEqual([]);
  expect((await cdp.send('Page.getAppManifest')).errors).toEqual([]);
});

test('opens while the robot is off, says so, and goes on by itself at the same address', async ({ page }) => {
  let server = await serve();
  await known(page, server);
  await page.goto(server.url);
  await workerReady(page);
  await server.close();
  await page.goto(`${server.url}/legs`);
  await expect(offPage(page)).toBeVisible();
  expect(await page.evaluate(() => caches.keys())).toEqual([]);
  // nothing under /api is answered by anything but the robot
  expect(await page.evaluate(() => fetch('/api/v1/session').catch(() => 'nothing'))).toBe('nothing');
  await expect(page.goto(`${server.url}/api/v1/logs`)).rejects.toThrow();
  await page.goto(`${server.url}/legs`).catch(() => undefined);
  await expect(offPage(page)).toBeVisible();
  server = await serve(undefined, undefined, server.port);
  await expect(page.locator('.bar')).toContainText('Motors off');
  expect(new URL(page.url()).pathname).toBe('/robot');
  await server.close();
});

test('pictures and videos pass by the worker, and it keeps none', async ({ page, open, server }) => {
  await open('/media', 'media');
  await workerReady(page);
  await page.reload();
  await expect.poll(() => page.evaluate(() => navigator.serviceWorker.controller !== null)).toBe(true);
  for (const kind of ['Photo', 'Video']) {
    await page.getByRole('region', { name: 'Photos and videos' }).getByRole('button', { name: kind }).first().click();
    await expect(page.getByRole('region', { name: 'Selected' }).getByText(kind, { exact: true })).toBeVisible();
    const loading = page.waitForEvent('download');
    await page.getByRole('link', { name: 'Download' }).click();
    expect(await (await loading).failure()).toBeNull();
  }
  await plays(page, 0.3);
  expect(await page.evaluate(() => caches.keys())).toEqual([]);
  expect(server.media).toHaveLength(4);
});

test('a servo, a sensor and the meters are there again after a reload and after the robot was off', async ({
  page,
}) => {
  let server = await serve();
  await known(page, server);
  await page.goto(server.url);
  await workerReady(page);
  for (const [path, heading] of [
    ['/arm/gripper', 'Gripper'],
    ['/sensors/scan', 'Lidar'],
    ['/computer', 'Sensors'],
  ] as const) {
    const there = async () => {
      await expect(page.getByRole('main').getByRole('heading', { name: heading }).first()).toBeVisible();
      expect(new URL(page.url()).pathname).toBe(path.replace('/arm', '/robot'));
    };
    await page.goto(server.url + path);
    await there();
    await page.reload();
    await there();
    await server.close();
    await page.reload();
    await expect(offPage(page)).toBeVisible();
    server = await serve(undefined, undefined, server.port);
    await there();
  }
  await page.goBack();
  await expect(page.getByRole('heading', { name: 'Lidar' }).first()).toBeVisible();
  await server.close();
});

test('a video goes on when the page is left, and control goes back', async ({ page, open, server }) => {
  await open('/', 'standing');
  await keepStanding(page);
  await page.getByRole('button', { name: 'Record video' }).click();
  await expect(page.getByRole('button', { name: 'Stop recording' })).toBeVisible();
  await expect.poll(() => server.robot.holder).toBeDefined();
  await page.goto(`${server.url}/icon.svg`);
  await expect.poll(() => server.robot.holder).toBeUndefined();
  expect(server.video).toBeDefined();
});

test('does not wait for minutes when the robot accepts and never answers', async ({ page }) => {
  const server = await serve();
  await page.goto(server.url);
  await workerReady(page);
  await server.close();
  const silent = createServer(() => undefined);
  await new Promise<void>((done) => silent.listen(server.port, '127.0.0.1', done));
  await page.goto(server.url);
  await expect(offPage(page)).toBeVisible();
  silent.close();
});

test('a new release brings its page at once and its worker without a second visit', async ({ page }) => {
  let server = await serve();
  await known(page, server);
  await page.goto(server.url);
  await workerReady(page);
  await server.close();
  server = await serve(undefined, undefined, server.port);
  server.files = {
    'index.html': dist('index.html').replace('</head>', '<meta name="release" content="newer" /></head>'),
    'worker.js': dist('worker.js').replaceAll('Is it switched on?', 'Is it on, asks the newer worker?'),
  };
  await page.goto(server.url);
  await expect(page.locator('meta[name="release"]')).toBeAttached();
  await expect.poll(() => server.asked.has('worker.js')).toBe(true);
  await expect
    .poll(() =>
      page.evaluate(async () => {
        const one = await navigator.serviceWorker.getRegistration();
        return !!one?.active && !one.installing && !one.waiting;
      }),
    )
    .toBe(true);
  await server.close();
  const asks = async () => {
    await page.goto(server.url);
    return page.getByRole('heading', { name: 'asks the newer worker' }).count();
  };
  await expect.poll(asks).toBe(1);
});

test('the worker can be taken away by a release that has none', async ({ page }) => {
  let server = await serve();
  await page.goto(server.url);
  await workerReady(page);
  await server.close();
  server = await serve(undefined, undefined, server.port);
  const without = '<!doctype html><title>A page without a worker</title>';
  server.files = {
    'index.html': without,
    'worker.js': readFileSync(new URL('../tools/no-worker.js', import.meta.url), 'utf8'),
  };
  // The open page may load itself anew at this moment, and one of the two loads is then broken off.
  await expect
    .poll(() =>
      page.goto(server.url).then(
        () => 'opened',
        () => 'broken off',
      ),
    )
    .toBe('opened');
  await expect.poll(() => registrations(page)).toBe(0);
  await server.close();
  await expect(page.goto(server.url)).rejects.toThrow();
});

test('the browser can be asked for its own message', async ({ page }) => {
  const server = await serve();
  await page.goto(server.url);
  await workerReady(page);
  await server.close();
  await page.goto(server.url);
  await page.getByText('The robot is on, and this page stays').click();
  const failed = page.waitForEvent('requestfailed', (request) => request.isNavigationRequest());
  await page.getByRole('button', { name: "Show the browser's own message" }).click();
  await failed;
  await expect(page.goto(server.url)).rejects.toThrow();
});

test('needs a certificate that the browser trusts, and leads to the warning when it is a new one', async ({
  playwright,
  browserName,
}) => {
  test.skip(browserName !== 'chromium', 'only Chromium takes a certificate for one start from the command line');
  const make = () => {
    const folder = mkdtempSync(join(tmpdir(), 'robot-certificate-'));
    const [key, cert] = [join(folder, 'key.pem'), join(folder, 'cert.pem')];
    const ask = ['req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256', '-nodes', '-days', '30'];
    execFileSync(
      'openssl',
      [...ask, '-subj', '/CN=robot-7f3a.local', '-addext', 'subjectAltName=DNS:robot-7f3a.local', '-keyout', key, '-out', cert],
      { stdio: 'ignore' },
    ); // prettier-ignore
    const der = execFileSync('sh', ['-c', `openssl x509 -in ${cert} -noout -pubkey | openssl pkey -pubin -outform der | openssl dgst -sha256 -binary | openssl base64`]); // prettier-ignore
    return { tls: { key: readFileSync(key, 'utf8'), cert: readFileSync(cert, 'utf8') }, pin: der.toString().trim() };
  };
  const first = make();
  let server = await serve(undefined, { open: true, tls: first.tls });
  const address = `https://robot-7f3a.local:${server.port}/`;
  const start = (more: string[], ignoreHTTPSErrors = false) =>
    playwright.chromium.launchPersistentContext('', {
      args: ['--host-resolver-rules=MAP robot-7f3a.local 127.0.0.1', ...more],
      ignoreHTTPSErrors,
    });
  const register = (page: Page) =>
    page.evaluate(() => navigator.serviceWorker.register('/worker.js').then(() => 'taken', () => 'refused')); // prettier-ignore

  const clicked = await start([], true); // the warning was clicked away
  const careless = await clicked.newPage();
  await careless.goto(address);
  expect(await register(careless)).toBe('refused');
  await clicked.close();

  const trusting = await start([`--ignore-certificate-errors-spki-list=${first.pin}`]);
  const page = await trusting.newPage();
  await page.goto(address);
  expect(await register(page)).toBe('taken');
  await workerReady(page);
  await server.close();
  await page.goto(address);
  await expect(page.getByRole('heading', { name: 'robot-7f3a does not answer. Is it switched on?' })).toBeVisible();
  // the robot is back with a certificate nobody has seen: the worker must not hide the browser's warning for good
  server = await serve(undefined, { open: true, tls: make().tls }, server.port);
  await page.getByText('The robot is on, and this page stays').click();
  const failed = page.waitForEvent('requestfailed', (request) => request.isNavigationRequest());
  await page.getByRole('button', { name: "Show the browser's own message" }).click();
  expect((await failed).failure()?.errorText).toContain('ERR_CERT');
  await trusting.close();
  await server.close();
});

test('a page left open at the sign-in does not work with a robot that has a newer page', async ({ page, server }) => {
  server.open = false;
  await known(page, server);
  await page.goto(server.url);
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  const script = /assets\/index-[\w-]+\.js/.exec(dist('index.html'))?.[0] ?? '';
  server.files = {
    'index.html': dist('index.html').replace(script, 'assets/newer.js'),
    'assets/newer.js': dist(script),
    // the model's file takes what it shares from the program by its name; under the old one the page would run twice
    ...Object.fromEntries(
      readdirSync(new URL('../dist/assets/', import.meta.url))
        .filter((file) => file.startsWith('model-'))
        .map((file) => [
          `assets/${file}`,
          dist(`assets/${file}`).replaceAll(script.replace('assets/', ''), 'newer.js'),
        ]),
    ),
  };
  await page.getByLabel('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.locator('.bar')).toContainText('Motors off');
  await expect(page.locator('script[src="/assets/newer.js"]')).toBeAttached();
});

test('without what the browser kept, only comfort is lost', async ({ page, server }) => {
  server.open = false;
  await page.goto(`${server.url}/settings/device`);
  await page.getByLabel('Password').fill(PASSWORD);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await page.getByRole('button', { name: 'Continue' }).click();
  // as Safari does it after 7 days of use without a visit here
  await page.evaluate(async () => {
    localStorage.clear();
    sessionStorage.clear();
    for (const one of await navigator.serviceWorker.getRegistrations()) await one.unregister();
  });
  await page.reload();
  await expect(page.locator('.bar')).toContainText('Motors off'); // signed in still
  await page.getByRole('button', { name: 'Continue' }).click();
  await expect(page).toHaveURL(`${server.url}/settings/device`); // where the reader was
  await workerReady(page);
});

/** Where the robot stands, once nothing moves and nobody is in control. */
async function atRest({ robot }: FakeServer) {
  await expect.poll(() => robot.holder).toBeUndefined();
  await expect.poll(() => robot.status).not.toMatch(/moving|settling/);
  return place(robot);
}
const place = ({ stand: { x, y, heading } }: FakeServer['robot']) => [x, y, heading];

test.describe('while it walks', () => {
  test.beforeEach(async ({ page, open }) => {
    await open('/', 'standing');
    await keepStanding(page);
    await expect(page.locator('.cam img')).toBeVisible();
    await page.keyboard.down('w');
  });
  test('going to another page and back ends the walk, and shows the same screen', async ({ page, server }) => {
    await expect.poll(() => server.robot.status).toBe('moving');
    await page.goto(`${server.url}/icon.svg`);
    const at = await atRest(server);
    await page.goBack();
    await expect(page.locator('.bar .st strong')).toContainText('Standing');
    expect(new URL(page.url()).pathname).toBe('/');
    await expect(page.getByRole('button', { name: 'Keep standing' })).toBeVisible();
    expect(server.robot.holder).toBeUndefined();
    expect(place(server.robot)).toEqual(at);
  });
});

test.describe('a tab that is left behind while it walks', () => {
  test.use({ turned: false }); // nobody can turn the clock of this browser
  test.skip(({ browserName }) => browserName !== 'chromium', 'only Chromium can be told to do this to a tab');
  const text = "document.querySelector('.bar .st strong')?.textContent ?? ''";
  async function walking(chrome: PlainChrome, server: FakeServer): Promise<Tab> {
    const { robot } = server;
    const tab = await chrome.open(`${server.url}/`);
    await tab.value(
      `localStorage.setItem(${JSON.stringify(`used ${server.robot.info.name}`)}, 'yes'); localStorage.setItem('told', 'yes')`,
    );
    await tab.send('Page.reload');
    const keep = "[...document.querySelectorAll('button')].find((b) => b.textContent === 'Keep standing')";
    const w = { key: 'w', code: 'KeyW', windowsVirtualKeyCode: 87, text: 'w' };
    // Time passes here, and a slow computer takes long: a robot that nobody controls lies down, and a late message ends
    // the control or the walk. Then the same is done again, as a person would.
    await expect
      .poll(async () => {
        if (robot.stand.y > 0) return true;
        if (robot.holder === undefined) {
          robot.standNow();
          await tab.value(`${keep}?.click()`);
        } else if (!/moving|settling/.test(robot.status)) {
          await tab.send('Input.dispatchKeyEvent', { type: 'keyUp', ...w });
          await tab.send('Input.dispatchKeyEvent', { type: 'keyDown', ...w });
        }
        return false;
      })
      .toBe(true);
    return tab;
  }
  test('kept in the back/forward cache: the walk ends, and the page is back by itself', async ({ server, chrome }) => {
    const tab = await walking(chrome, server);
    await tab.value("log = []; addEventListener('pageshow', (e) => log.push(e.persisted)); 1");
    await tab.send('Page.navigate', { url: `${server.url}/icon.svg` });
    await expect.poll(() => server.robot.clients.size).toBe(0);
    const at = await atRest(server);
    await tab.value('history.back()');
    await expect.poll(() => tab.value('globalThis.log?.join()').catch(() => '')).toBe('true'); // the same page, not a new one
    await expect.poll(() => server.robot.clients.size).toBe(1);
    await expect.poll(() => tab.value(text)).toMatch(/Standing|Lying down|Motors off/);
    expect(await tab.value('location.pathname')).toBe('/');
    expect(server.robot.holder).toBeUndefined();
    expect(place(server.robot)).toEqual(at);
  });

  test('frozen and woken: the robot rests, and the page is back by itself', async ({ server, chrome }) => {
    const tab = await walking(chrome, server);
    await tab.value(
      "log = []; for (const e of ['freeze', 'resume']) document.addEventListener(e, () => log.push(e)); 1",
    );
    await chrome.open('about:blank');
    await tab.send('Page.setWebLifecycleState', { state: 'frozen' });
    const at = await atRest(server);
    server.cut(); // the robot lets a silent page go after a while
    await chrome.send('Target.activateTarget', { targetId: tab.id });
    await tab.send('Page.setWebLifecycleState', { state: 'active' });
    await expect.poll(() => tab.value('log.join()')).toBe('freeze,resume');
    await expect.poll(() => server.robot.clients.size).toBe(1);
    await expect.poll(() => tab.value(text)).toMatch(/Standing|Lying down|Motors off/);
    expect(await tab.value('location.pathname')).toBe('/');
    expect(server.robot.holder).toBeUndefined();
    expect(place(server.robot)).toEqual(at);
  });

  test('thrown out of memory while the robot goes off: the same screen, when it is on again', async ({ chrome }) => {
    let server = await serve();
    const tab = await walking(chrome, server);
    await tab.value('navigator.serviceWorker.ready.then(() => 1)');
    await tab.leave(); // a tab that somebody inspects is never thrown out
    await chrome.open('about:blank'); // nor the one in front
    await chrome.discard(`${server.url}/`);
    await atRest(server);
    await server.close();
    const left = (await chrome.targets()).find(({ url }) => url.startsWith(server.url));
    await chrome.send('Target.activateTarget', { targetId: left?.targetId });
    const back = await chrome.enter(left?.targetId ?? '');
    await expect.poll(() => back.value('document.wasDiscarded')).toBe(true);
    // The browser may have fetched the page again while the robot was still on. Then it is asked for once more.
    await expect
      .poll(async () => {
        const title = await back.value('document.title');
        if (title === 'Hexodus') await back.send('Page.reload');
        return title;
      })
      .toContain('does not answer');
    server = await serve(undefined, undefined, server.port);
    await expect.poll(() => back.value(text)).toContain('Motors off');
    expect(await back.value('location.pathname')).toBe('/');
    await server.close();
  });
});

test.describe('the help to install it', () => {
  test('stands at the end of This device, and opens when it is asked for', async ({ page, open, browserName }) => {
    await open('/settings/device');
    await expect(page.locator('ol.steps')).toHaveCount(0);
    await page.getByRole('button', { name: 'How to install' }).click();
    if (browserName === 'firefox') await expect(page.getByText('Firefox supports this only on Windows.')).toBeVisible();
    else {
      await expect(page.locator('ol.steps li').first()).toContainText(
        "If the browser warned about the robot's certificate",
      );
      await expect(page.locator('ol.steps')).toContainText(
        browserName === 'webkit' ? 'Add to Dock' : 'Install page as',
      );
    }
  });
  test("is one button where the browser makes an offer, and shows the browser's question", async ({ page, open }) => {
    await open('/settings/device');
    await page.evaluate(() => {
      const offer = new Event('beforeinstallprompt');
      Object.assign(offer, { prompt: () => Promise.resolve((document.title = 'asked')) });
      dispatchEvent(offer);
    });
    await page.getByRole('button', { name: 'Install...' }).click();
    await expect(page).toHaveTitle('asked');
    await page.evaluate(() => dispatchEvent(new Event('appinstalled')));
    await expect(page.getByText('Installed', { exact: true })).toBeVisible();
  });
  test('stands behind the three dots of Home, too, as long as it is not installed', async ({ page, open }) => {
    await open('/');
    const more = page.getByRole('button', { name: 'More' });
    const entry = page.getByRole('button', { name: 'Install app' });
    await more.click();
    await entry.click();
    await expect(page.getByRole('dialog')).toContainText(/Install as an app.*(certificate|only on Windows)/s);
    await page.keyboard.press('Escape');
    await page.evaluate(() => {
      const offer = new Event('beforeinstallprompt');
      Object.assign(offer, { prompt: () => Promise.resolve((document.title = 'asked')) });
      dispatchEvent(offer);
    });
    await more.click();
    await entry.click();
    await expect(page).toHaveTitle('asked');
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await page.evaluate(() => dispatchEvent(new Event('appinstalled')));
    await more.click();
    await expect(page.getByRole('button', { name: 'Keyboard shortcuts' })).toBeVisible();
    await expect(entry).toHaveCount(0);
  });
});
