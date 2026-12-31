// The service worker. It has one purpose: when the robot does not answer, a page of its own comes in place of the
// browser's error, says so, and goes on by itself when the robot is back.
//
// It keeps no file. The page of the robot always comes from the robot, so an old one can never drive a newer robot, and
// what this file does wrong costs no more than that one page. How to take it away: docs/how-to/release.md.

const PATIENCE = 5000; // a robot that is off mostly gives no answer at all, and a browser waits for minutes

self.addEventListener('install', () => self.skipWaiting()); // a newer one never waits for the older one to end

self.addEventListener('fetch', (event) => {
  const { request } = event;
  // only what is opened as a page, never what the page asks for, and never a download
  if (request.mode !== 'navigate' || new URL(request.url).pathname.startsWith('/api/')) return;
  const late = new Promise((done) => setTimeout(done, PATIENCE)).then(noAnswer);
  // a tab that the browser threw out of memory asks for the page as it was kept, however old; it gets the robot's own
  event.respondWith(Promise.race([fetch(request, { cache: 'no-cache' }).catch(noAnswer), late]));
});

function noAnswer() {
  const { hostname } = self.location;
  const name = hostname.endsWith('.local') ? hostname.slice(0, -6) : `The robot at ${hostname}`;
  const headers = {
    'Content-Type': 'text/html; charset=utf-8',
    'Content-Security-Policy':
      "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'",
  };
  return new Response(PAGE.replaceAll('ROBOT', name), { headers });
}

const PAGE = `<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <meta name="color-scheme" content="light dark" />
    <title>ROBOT does not answer</title>
    <style>
      body {
        margin: 0;
        font: 16px/1.4 system-ui, sans-serif;
        color: light-dark(#16212a, #e8eef1);
        background: light-dark(#e6eaec, #12191e);
      }
      main { max-width: 34rem; margin: 15vh auto 0; padding: 0 16px; }
      h1 { font-size: 24px; }
      button { font: inherit; padding: 8px 14px; }
      details { margin-top: 32px; }
    </style>
  </head>
  <body>
    <main>
      <h1>ROBOT does not answer. Is it switched on?</h1>
      <p role="status">This page keeps asking, and goes on by itself. After it is switched on the robot needs a minute or two.</p>
      <p>If the robot is on, it cannot be stopped from here now. Its power switch stops it. The robot then drops.</p>
      <details>
        <summary>The robot is on, and this page stays</summary>
        <p>Is this computer in the same network as the robot? If yes, the browser may have a reason that it tells only by
        itself, for example a new certificate of the robot.</p>
        <button type="button">Show the browser's own message</button>
      </details>
    </main>
    <script>
      let asking = false;
      async function ask() {
        if (asking || document.hidden) return;
        asking = true;
        try {
          await fetch('/api/v1/session', { cache: 'no-store', signal: AbortSignal.timeout(4000) });
          location.reload();
        } catch {
          asking = false;
        }
      }
      setInterval(ask, 3000);
      document.addEventListener('visibilitychange', ask);
      // without this program the browser meets the robot itself; the next visit that works brings it back
      document.querySelector('button').addEventListener('click', async () => {
        const all = await navigator.serviceWorker.getRegistrations();
        await Promise.all(all.map((one) => one.unregister()));
        location.reload();
      });
    </script>
  </body>
</html>
`;
