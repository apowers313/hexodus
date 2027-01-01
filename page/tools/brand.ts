// Makes the logo files in ../brand and the icons of the page in public/:  npm run brand
// The mark is drawn from the measures below. The name comes as outlines from brand/source/name.svg.
// brand/README.md says what each file is for.
import { mkdir, readFile, rm, writeFile } from 'node:fs/promises';
import { chromium } from '@playwright/test';

const BLACK = '#16181d';
const WHITE = '#ffffff';
const ORANGE = '#f76707';
const ORANGE_ON_DARK = '#ff922b'; // a lighter orange, for black and dark backgrounds

type Version = 'color-on-light' | 'color-on-dark' | 'black' | 'white';
interface Colors {
  hexagon: string;
  arrow: string;
  name: string;
}
const COLORS: Record<Version, Colors> = {
  'color-on-light': { hexagon: BLACK, arrow: ORANGE, name: BLACK },
  'color-on-dark': { hexagon: WHITE, arrow: ORANGE_ON_DARK, name: WHITE },
  black: { hexagon: BLACK, arrow: BLACK, name: BLACK },
  white: { hexagon: WHITE, arrow: WHITE, name: WHITE },
};
const VERSIONS = Object.keys(COLORS) as Version[];

// ---- the mark: a regular hexagon band on a point, open where an arrow leaves it up and to the right.
// The center of the hexagon is (0, 0), its corners are 100 away, and y grows downward.
type Point = readonly [number, number];
const RADIUS = 100;
const INNER = 65; // the corners of the band's inner edge
const COS = Math.cos(Math.PI / 6);
const SIN = 0.5;
const BAND = (RADIUS - INNER) * COS; // how thick the band is
const SHAFT = BAND / 2; // the arrow is as thick as the band
const OPENING = SHAFT + 9.4; // half the width of the gap that the arrow leaves through
const TAIL = -9; // along the arrow from the center: where it begins,
const NECK = 110; // where the shaft meets the head,
const BARB = 103; // where the head is widest,
const TIP = 167; // and where it ends
const BARB_OUT = 40.5; // how far the head reaches to each side
/** The clear space around the logo: twice the thickness of the band. */
const CLEAR = 2 * BAND;

/** A point given along the arrow and across it. */
const at = (along: number, across: number): Point => [along * COS + across * SIN, across * COS - along * SIN];
const corners = (radius: number) => {
  const corner = (degrees: number): Point => {
    const angle = (degrees * Math.PI) / 180;
    return [radius * Math.cos(angle), radius * Math.sin(angle)];
  };
  return {
    top: corner(-90),
    upperRight: corner(-30),
    lowerRight: corner(30),
    bottom: corner(90),
    lowerLeft: corner(150),
    upperLeft: corner(210),
  };
};
/** Where the line from a to b meets the line that runs along the arrow, this far across it. */
const cut = (a: Point, b: Point, across: number): Point => {
  const [before, after] = [a[0] * SIN + a[1] * COS - across, b[0] * SIN + b[1] * COS - across];
  const share = before / (before - after);
  return [a[0] + share * (b[0] - a[0]), a[1] + share * (b[1] - a[1])];
};
const outline = (points: readonly Point[]) =>
  `M${points.map(([x, y]) => `${x.toFixed(2)} ${y.toFixed(2)}`).join('L')}Z`;
const [outer, inner] = [corners(RADIUS), corners(INNER)];
const HEXAGON = outline([
  cut(outer.top, outer.upperRight, -OPENING),
  ...[outer.top, outer.upperLeft, outer.lowerLeft, outer.bottom, outer.lowerRight],
  cut(outer.upperRight, outer.lowerRight, OPENING),
  cut(inner.upperRight, inner.lowerRight, OPENING),
  ...[inner.lowerRight, inner.bottom, inner.lowerLeft, inner.upperLeft, inner.top],
  cut(inner.top, inner.upperRight, -OPENING),
]);
const ARROW = outline([
  ...[at(TAIL, -SHAFT), at(NECK, -SHAFT), at(BARB, -BARB_OUT), at(TIP, 0)],
  ...[at(BARB, BARB_OUT), at(NECK, SHAFT), at(TAIL, SHAFT)],
]);

// ---- the name, as outlines: 100 units are the size of the type and the baseline is y = 0
const root = new URL('../../brand/', import.meta.url);
const source = await readFile(new URL('source/name.svg', root), 'utf8');
const found = /viewBox="([-\d. ]+)"[\s\S]*data-x-height="([\d.]+)" d="([^"]+)"/.exec(source);
if (!found) throw new Error('brand/source/name.svg is not as this program expects it');
const [, view = '', height = '', LETTERS = ''] = found;
const [nameLeft = 0, nameTop = 0, nameWidth = 0, nameHeight = 0] = view.split(' ').map(Number);
const X_HEIGHT = Number(height);

// ---- drawings: what is drawn, and the box it fills
interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}
interface Art {
  box: Box;
  body: string;
}
const mark = ({ hexagon, arrow }: Colors): Art => ({
  box: { x: -RADIUS * COS, y: -RADIUS, width: RADIUS * COS + at(TIP, 0)[0], height: 2 * RADIUS },
  body: `<path fill="${hexagon}" d="${HEXAGON}"/><path fill="${arrow}" d="${ARROW}"/>`,
});
/** The name at this size, its left edge at x and its baseline at y. */
const name = (color: string, size: number, x: number, y: number): Art => {
  const scale = size / 100;
  return {
    box: { x, y: y + nameTop * scale, width: nameWidth * scale, height: nameHeight * scale },
    body: `<path fill="${color}" transform="translate(${(x - nameLeft * scale).toFixed(2)} ${y.toFixed(2)}) scale(${scale})" d="${LETTERS}"/>`,
  };
};
const together = (...parts: Art[]): Art => {
  const left = Math.min(...parts.map((p) => p.box.x));
  const top = Math.min(...parts.map((p) => p.box.y));
  const right = Math.max(...parts.map((p) => p.box.x + p.box.width));
  const bottom = Math.max(...parts.map((p) => p.box.y + p.box.height));
  return {
    box: { x: left, y: top, width: right - left, height: bottom - top },
    body: parts.map((p) => p.body).join(''),
  };
};
const KINDS = {
  /** The mark alone, in a square. */
  mark: (colors: Colors): Art => {
    const { box, body } = mark(colors);
    return { box: { ...box, y: box.y - (box.width - box.height) / 2, height: box.width }, body };
  },
  /** The mark with the name to its right: the small letters stand level with the middle of the hexagon. */
  lockup: (colors: Colors): Art => {
    const drawn = mark(colors);
    return together(drawn, name(colors.name, 118, drawn.box.x + drawn.box.width + 26, (X_HEIGHT * 1.18) / 2));
  },
  /** The mark with the name under it, centered on the hexagon. */
  'lockup-stacked': (colors: Colors): Art =>
    together(mark(colors), name(colors.name, 96, (-nameWidth * 0.96) / 2, RADIUS + 22 - nameTop * 0.96)),
  /** The name alone. */
  wordmark: (colors: Colors): Art => name(colors.name, 100, 0, 0),
};
type Kind = keyof typeof KINDS;
const FOLDER: Record<Kind, string> = {
  mark: 'logo/mark',
  lockup: 'logo/lockup/horizontal',
  'lockup-stacked': 'logo/lockup/stacked',
  wordmark: 'logo/wordmark',
};
/** The sizes of the PNG files: the mark by its side, the others by their width. */
const SIZES: Record<Kind, number[]> = {
  mark: [16, 32, 48, 64, 128, 256, 512, 1024],
  lockup: [400, 800, 1600],
  'lockup-stacked': [400, 800, 1600],
  wordmark: [400, 800],
};

/** A drawing as a file: with this much room around it, and on this background. */
const svg = ({ box, body }: Art, room = 0, back = '') => {
  const [x, y, width, tall] = [box.x - room, box.y - room, box.width + 2 * room, box.height + 2 * room];
  const ground =
    back &&
    `<rect x="${x.toFixed(2)}" y="${y.toFixed(2)}" width="${width.toFixed(2)}" height="${tall.toFixed(2)}" fill="${back}"/>`;
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${x.toFixed(2)} ${y.toFixed(2)} ${width.toFixed(2)} ${tall.toFixed(2)}">${ground}${body}</svg>\n`;
};
/** A drawing set into a field of this size, taking this share of its width, on a ground with corners this round. */
const field = (art: Art, width: number, tall: number, share: number, ground: string, round = 0) => {
  const scale = (width * share) / art.box.width;
  const [x, y] = [
    width / 2 - (art.box.x + art.box.width / 2) * scale,
    tall / 2 - (art.box.y + art.box.height / 2) * scale,
  ];
  return (
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${width} ${tall}"><rect width="${width}" height="${tall}" rx="${round}" fill="${ground}"/>` +
    `<g transform="translate(${x.toFixed(2)} ${y.toFixed(2)}) scale(${scale.toFixed(4)})">${art.body}</g></svg>\n`
  );
};

// ---- writing
let files = 0;
const put = async (path: string, data: string | Buffer, folder = root) => {
  const file = new URL(path, folder);
  await mkdir(new URL('.', file), { recursive: true });
  await writeFile(file, data);
  files += 1;
};
const browser = await chromium.launch();
const sheet = await browser.newPage();
/** A drawing as a PNG this wide; as high as its own shape, or as told. */
const png = async (drawing: string, width: number, tall?: number) => {
  const box = /viewBox="[-\d.]+ [-\d.]+ ([\d.]+) ([\d.]+)"/.exec(drawing);
  const high = tall ?? Math.round((width * Number(box?.[2])) / Number(box?.[1]));
  await sheet.setViewportSize({ width, height: high });
  const address = `data:image/svg+xml;base64,${Buffer.from(drawing).toString('base64')}`;
  await sheet.setContent(
    `<body style="margin:0"><img width="${width}" height="${high}" style="display:block" src="${address}">`,
  );
  await sheet.locator('img').evaluate((img: HTMLImageElement) => img.decode());
  return sheet.screenshot({ omitBackground: true });
};
/** Several PNG pictures in one .ico file. */
const ico = (pictures: { size: number; data: Buffer }[]) => {
  const head = Buffer.alloc(6 + 16 * pictures.length);
  head.writeUInt16LE(1, 2);
  head.writeUInt16LE(pictures.length, 4);
  let place = head.length;
  pictures.forEach(({ size, data }, index) => {
    const entry = 6 + 16 * index;
    head.writeUInt8(size, entry);
    head.writeUInt8(size, entry + 1);
    head.writeUInt16LE(1, entry + 4);
    head.writeUInt16LE(32, entry + 6);
    head.writeUInt32LE(data.length, entry + 8);
    head.writeUInt32LE(place, entry + 12);
    place += data.length;
  });
  return Buffer.concat([head, ...pictures.map((p) => p.data)]);
};

for (const made of ['logo', 'icons', 'colors', 'guide'])
  await rm(new URL(made, root), { recursive: true, force: true });

// ---- the logo: every kind in every version, on nothing; and the color and one-color versions on white and on black
/** version, what it is called on a ground, the ground and its color */
const GROUNDS: [Version, string, string, string][] = [
  ['color-on-light', 'color', 'white', WHITE],
  ['black', 'black', 'white', WHITE],
  ['color-on-dark', 'color', 'black', BLACK],
  ['white', 'white', 'black', BLACK],
];
for (const kind of Object.keys(KINDS) as Kind[]) {
  for (const version of VERSIONS) {
    const drawing = svg(KINDS[kind](COLORS[version]));
    const file = `hexodus-${kind}-${version}`;
    await put(`${FOLDER[kind]}/svg/${version}/${file}.svg`, drawing);
    for (const size of SIZES[kind]) {
      await put(
        `${FOLDER[kind]}/png/${version}/${file}-${size}${kind === 'mark' ? '' : 'w'}.png`,
        await png(drawing, size),
      );
    }
  }
  for (const [version, look, ground, color] of GROUNDS) {
    const drawing = svg(KINDS[kind](COLORS[version]), CLEAR, color);
    const file = `hexodus-${kind}-${look}-on-${ground}`;
    await put(`logo/with-background/on-${ground}/svg/${file}.svg`, drawing);
    const size = kind === 'mark' ? 512 : 800;
    await put(
      `logo/with-background/on-${ground}/png/${file}-${size}${kind === 'mark' ? '' : 'w'}.png`,
      await png(drawing, size),
    );
  }
}

// ---- icons
const light = mark(COLORS['color-on-light']);
const dark = mark(COLORS['color-on-dark']);
const square = KINDS.mark(COLORS['color-on-light']).box;
/** For browser tabs: black on a light tab, white on a dark one. A page that forbids styles inside files shows it all black. */
const favicon =
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${square.x.toFixed(2)} ${square.y.toFixed(2)} ${square.width.toFixed(2)} ${square.height.toFixed(2)}">` +
  `<style>.h{fill:${BLACK}}.a{fill:${ORANGE}}@media (prefers-color-scheme:dark){.h{fill:${WHITE}}.a{fill:${ORANGE_ON_DARK}}}</style>` +
  `<path class="h" d="${HEXAGON}"/><path class="a" d="${ARROW}"/></svg>\n`;
const rounded = field(dark, 512, 512, 0.7, BLACK, 112); // a tile that shows on light and on dark
const full = field(dark, 512, 512, 0.66, BLACK); // for systems that round the corners themselves
const maskable = field(dark, 512, 512, 0.56, BLACK); // whatever shape is cut out, the middle 80% stays
const tab = field(dark, 512, 512, 0.8, BLACK, 96); // for tabs too: it shows on light and on dark, and needs no style
await put('icons/favicon/favicon.svg', favicon);
await put('icons/favicon/favicon-on-black.svg', tab);
const small = await Promise.all([16, 32, 48].map(async (size) => ({ size, data: await png(tab, size) })));
for (const { size, data } of small) await put(`icons/favicon/favicon-${size}.png`, data);
await put('icons/favicon/favicon.ico', ico(small));
await put('icons/app/app-icon-rounded.svg', rounded);
await put('icons/app/app-icon-square.svg', full);
await put('icons/app/app-icon-maskable.svg', maskable);
await put('icons/app/apple-touch-icon.png', await png(full, 180));
for (const size of [192, 512]) {
  await put(`icons/app/android-chrome-${size}.png`, await png(rounded, size));
  await put(`icons/app/maskable-${size}.png`, await png(maskable, size));
}
const avatar = field(dark, 512, 512, 0.6, BLACK); // stays whole in a circle
await put('icons/avatar/hexodus-avatar.svg', avatar);
for (const size of [72, 512, 1024]) await put(`icons/avatar/hexodus-avatar-${size}.png`, await png(avatar, size));
for (const [file, width, tall] of [
  ['open-graph-1200x630', 1200, 630],
  ['github-social-preview-1280x640', 1280, 640],
] as const) {
  const card = field(KINDS.lockup(COLORS['color-on-dark']), width, tall, 0.62, BLACK);
  await put(`icons/social/${file}.svg`, card);
  await put(`icons/social/${file}.png`, await png(card, width, tall));
}

// ---- colors
const PALETTE = [
  { name: 'Black', token: 'black', color: BLACK, use: 'hexagon and name on white' },
  { name: 'Orange', token: 'orange', color: ORANGE, use: 'the arrow on white' },
  { name: 'Orange on dark', token: 'orange-on-dark', color: ORANGE_ON_DARK, use: 'the arrow on black' },
  { name: 'White', token: 'white', color: WHITE, use: 'hexagon and name on black' },
];
const swatches = PALETTE.map(({ name: title, color, use }, index) => {
  const x = 20 + index * 230;
  return (
    `<rect x="${x}" y="20" width="210" height="120" rx="10" fill="${color}" stroke="#ced4da"/>` +
    `<text x="${x}" y="166" font-weight="700" font-size="17">${title}</text><text x="${x}" y="188" font-size="15" font-family="ui-monospace, monospace">${color}</text>` +
    `<text x="${x}" y="209" font-size="14" fill="#495057">${use}</text>`
  );
}).join('');
const palette = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 950 226" font-family="system-ui, sans-serif" fill="${BLACK}"><rect width="950" height="226" fill="#ffffff"/>${swatches}</svg>\n`;
await put('colors/palette.svg', palette);
await put('colors/palette.png', await png(palette, 1900));
await put(
  'colors/tokens.json',
  `${JSON.stringify(Object.fromEntries(PALETTE.map(({ token, color }) => [token, color])), null, 2)}\n`,
);
await put(
  'colors/tokens.css',
  `:root {\n${PALETTE.map(({ token, color }) => `  --hexodus-${token}: ${color};`).join('\n')}\n}\n`,
);

// ---- the pictures of the guide
const lockup = KINDS.lockup(COLORS['color-on-light']);
const [gap, edge] = [lockup.box.x - CLEAR, lockup.box.y - CLEAR];
const [wide, tall] = [lockup.box.width + 2 * CLEAR, lockup.box.height + 2 * CLEAR];
const note = `font-size="15" fill="${ORANGE}"`;
const across = (x: number) =>
  `<path d="M${x} 66h${CLEAR}" stroke="${ORANGE}" stroke-width="2.5"/><text x="${x + CLEAR / 2}" y="86" text-anchor="middle" ${note}>2 b</text>`;
const down = (y: number) =>
  `<path d="M0 ${y}v${CLEAR}" stroke="${ORANGE}" stroke-width="2.5"/><text x="9" y="${y + CLEAR / 2 + 5}" ${note}>2 b</text>`;
await put(
  'guide/clear-space.svg',
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${gap - 30} ${edge - 30} ${wide + 60} ${tall + 60}" font-family="system-ui, sans-serif">` +
    `<rect x="${gap - 30}" y="${edge - 30}" width="${wide + 60}" height="${tall + 60}" fill="#ffffff"/>` +
    `<rect x="${gap}" y="${edge}" width="${wide}" height="${tall}" fill="none" stroke="#adb5bd" stroke-width="1.5" stroke-dasharray="7 6"/>` +
    `${lockup.body}${across(gap)}${across(lockup.box.x + lockup.box.width)}${down(edge)}${down(lockup.box.y + lockup.box.height)}` +
    `<path d="M${-RADIUS * COS} 0h${BAND}" stroke="${ORANGE}" stroke-width="2.5"/><text x="${-RADIUS * COS - 8}" y="5" text-anchor="end" ${note}>b</text></svg>\n`,
);
/** Words at a place, with a line to what they name. */
const label = (text: string, x: number, y: number, toX: number, toY: number) =>
  `<path d="M${x} ${y + (toY > y ? 7 : -17)}L${toX} ${toY}" stroke="#868e96" stroke-width="1.5"/>` +
  `<text x="${x}" y="${y}" text-anchor="middle" font-size="15" fill="#343a40">${text}</text>`;
await put(
  'guide/anatomy.svg',
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="-190 -160 480 330" font-family="system-ui, sans-serif"><rect x="-190" y="-160" width="480" height="330" fill="#ffffff"/>${light.body}` +
    `${label('the hexagon: a regular band on a point', -40, 152, -40, 62)}${label('the arrow: as thick as the band', 150, -128, 117, -68)}` +
    `${label('the opening the arrow leaves through', 150, 122, 79, -23)}</svg>\n`,
);
/** One example for the guide: a logo this wide on a ground, with what is done to it and what stands beside it. */
const example = (art: Art, ground: string, done = '', beside = '', width = 190) => {
  const scale = width / art.box.width;
  const [x, y] = [160 - (art.box.x + art.box.width / 2) * scale, 90 - (art.box.y + art.box.height / 2) * scale];
  return (
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 180"><rect width="320" height="180" rx="8" fill="${ground}" stroke="#ced4da"/>${beside}` +
    `<g ${done}><g transform="translate(${x.toFixed(2)} ${y.toFixed(2)}) scale(${scale.toFixed(4)})">${art.body}</g></g></svg>\n`
  );
};
const plain = KINDS.lockup(COLORS['color-on-light']);
const about = (change: string) => `transform="translate(160 90) ${change} translate(-160 -90)"`;
const shadow = '<filter id="shadow"><feDropShadow dx="5" dy="6" stdDeviation="4" flood-opacity="0.55"/></filter>';
const words = (text: string, x: number, y: number) =>
  `<text x="${x}" y="${y}" font-family="system-ui, sans-serif" font-size="15" fill="#495057">${text}</text>`;
const EXAMPLES: Record<string, string> = {
  'do-color-on-white': example(plain, WHITE),
  'do-color-on-black': example(KINDS.lockup(COLORS['color-on-dark']), BLACK),
  'do-white-on-color': example(KINDS.lockup(COLORS.white), '#c2410c'),
  'do-black-on-light': example(KINDS.lockup(COLORS.black), '#e9ecef'),
  'dont-stretch': example(plain, WHITE, about('scale(1.3 0.7)')),
  'dont-recolor': example(KINDS.lockup({ hexagon: '#1565c0', arrow: '#2f9e44', name: '#1565c0' }), WHITE),
  'dont-swap-colors': example(KINDS.lockup({ hexagon: ORANGE, arrow: BLACK, name: ORANGE }), WHITE),
  'dont-rotate': example(plain, WHITE, about('rotate(-14)')),
  'dont-outline': example(plain, WHITE).replaceAll('<path fill', `<path stroke="${ORANGE}" stroke-width="7" fill`),
  'dont-shadow': example(plain, WHITE, 'filter="url(#shadow)"', shadow),
  'dont-rearrange': example(
    together(name(BLACK, 118, -620, (X_HEIGHT * 1.18) / 2), mark(COLORS['color-on-light'])),
    WHITE,
  ),
  'dont-low-contrast': example(plain, '#4a4f57'),
  'dont-other-font': example(
    mark(COLORS['color-on-light']),
    WHITE,
    'transform="translate(-92 0)"',
    `<text x="118" y="104" font-family="Georgia, serif" font-size="40" font-style="italic" fill="${BLACK}">Hexodus</text>`,
    72,
  ),
  'dont-crowd': example(
    KINDS['lockup-stacked'](COLORS['color-on-light']),
    WHITE,
    '',
    words('Other text or a border', 14, 30) +
      words('right against it,', 196, 98) +
      words('with no room around', 14, 166),
    118,
  ),
};
for (const [file, drawing] of Object.entries(EXAMPLES)) await put(`guide/${file}.svg`, drawing);

// ---- the page's own icons. The page allows no styles inside files, so its tab takes the one on black.
const page = new URL('../public/', import.meta.url);
await put('icon.svg', tab, page);
await put('icon-192.png', await png(rounded, 192), page);
await put('icon-512.png', await png(rounded, 512), page);
await put('icon-maskable-512.png', await png(maskable, 512), page);
await put('apple-touch-icon.png', await png(full, 180), page);
await browser.close();
console.log(`${files} files written`);
