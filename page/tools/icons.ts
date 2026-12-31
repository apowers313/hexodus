// Draws the pictures of the installed page from public/icon.svg:  npm run icons
// Browsers and computers take the SVG in few places only, so they get these files.
import { readFile } from 'node:fs/promises';
import { chromium } from '@playwright/test';

const BACK = '#e6eaec';
const folder = new URL('../public/', import.meta.url);
const drawing = `data:image/svg+xml;base64,${(await readFile(new URL('icon.svg', folder))).toString('base64')}`;
/** name, pixels, how much of the width the drawing takes, and what lies behind it */
const FILES: [string, number, number, string][] = [
  ['icon-192.png', 192, 1, 'transparent'],
  ['icon-512.png', 512, 1, 'transparent'],
  ['icon-maskable-512.png', 512, 0.66, BACK], // whatever shape is cut out, the middle 80% stays
  ['apple-touch-icon.png', 180, 0.8, BACK], // Apple's systems paint what is transparent black
];
const browser = await chromium.launch();
for (const [name, size, part, back] of FILES) {
  const page = await browser.newPage({ viewport: { width: size, height: size } });
  await page.setContent(
    `<body style="margin:0;height:100vh;display:grid;place-items:center;background:${back}"><img src="${drawing}" width="${size * part}">`,
  );
  await page.locator('img').evaluate((img: HTMLImageElement) => img.decode());
  await page.screenshot({ path: new URL(name, folder).pathname, omitBackground: true });
}
await browser.close();
