// The thing under a finger: where it stands on the floor and how it is turned, from its color in the camera's picture.
// A point of the picture alone is no place: pressed on its top face, a block 6 cm high would stand centimeters behind itself.
import type { Vec } from '../robot/shape.ts';

export interface Picture {
  data: ArrayLike<number>; // red, green, blue and one more for each pixel
  width: number;
  height: number;
}
export interface Thing {
  /** its middle; of a long thing the part that was pressed */
  at: [number, number];
  /** the way from jaw to jaw across its narrow side: counterclockwise from straight left of the body, a quarter turn at most */
  turn: number;
  /** meters, to a centimeter or so; 0 where the picture does not show it */
  high: number;
}
type Point = [number, number];

// How far two colors are apart, in parts of their brightness: a side in the shade has the color of the side in the light.
const APART = [0.02, 0.03, 0.045, 0.06, 0.08, 0.1, 0.13, 0.16];
const ALIKE = 1.03; // the part of the picture that grows least with the next of them has its true edge; of those alike, the last
const MORE = 1.1;
const SAMPLES = 1000;
const DARK = 20; // added to the brightness: what is nearly black has no color to go by, and is one thing
const LONGEST = 0.2; // meters: what seems longer is the floor, or furniture
const FEW = 40; // pixels
const SQUARE = 0.02; // where its edges fit several heights nearly alike, the one counts at which it is about as deep as wide
const PART = 0.025; // meters to each side of the finger: of a long thing it means this much
const HEIGHTS = [0, 0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.07]; // meters that a thing may be high
const COLUMNS = 40; // directions from the camera in which its edges are looked for, each at least so many pixels wide:
const WIDE = 2;
const JUMP = 0.01; // meters from one direction to the next that the edge of a thing does not go
const AROUND = 5; // radians: what fills more of the way round the camera is right under it

/** A color without its brightness, in a thing's own light or shade: the parts of red, green and blue. */
type Tint = [number, number, number];
const tintOf = ({ data }: Picture, k: number): Tint => {
  const [r, g, b] = [data[4 * k] ?? 0, data[4 * k + 1] ?? 0, data[4 * k + 2] ?? 0];
  const all = r + g + b + DARK;
  return [r / all, g / all, b / all];
};
const apart = (a: Tint, b: Tint) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);

/** What belongs to it and hangs together with this pixel; nothing when that runs out of the picture, but at its upper edge. */
function around(picture: Picture, from: number, belongs: (tint: Tint) => boolean): number[] | undefined {
  const { width, height } = picture;
  const seen = new Uint8Array(width * height);
  const list = [from];
  seen[from] = 1;
  for (const k of list) {
    const u = k % width;
    if (!u || u === width - 1 || k >= width * (height - 1)) return undefined;
    for (const n of [k - 1, k + 1, k - width, k + width]) {
      if (n < 0 || seen[n]) continue;
      seen[n] = 1;
      if (belongs(tintOf(picture, n))) list.push(n);
    }
  }
  return list;
}
/** The pixels of the thing that this one shows; few or none where its color does not tell it from what is around it. */
function pixelsOf(picture: Picture, from: number): number[] {
  const own = tintOf(picture, from);
  let list: number[] = [];
  let [before, least] = [0, Infinity];
  for (const most of APART) {
    const more = around(picture, from, (tint) => apart(tint, own) < most);
    if (!more) break; // it runs into the floor, and with more so the more
    const grows = before ? more.length / before : Infinity;
    if (more.length >= FEW && grows <= least * ALIKE) [list, least] = [more, Math.min(least, grows)];
    before = more.length;
  }
  // a side in the shade may be as far from its own top as another thing is from the floor: then all counts that is nearer to
  // it than to the floor, which is most of the picture
  const count = picture.width * picture.height;
  const some = Array.from({ length: SAMPLES }, (_, n) => tintOf(picture, Math.floor(((n + 0.5) * count) / SAMPLES)));
  const middle = (c: 0 | 1 | 2) => some.map((tint) => tint[c]).sort((a, b) => a - b)[SAMPLES / 2] ?? 0;
  const floor: Tint = [middle(0), middle(1), middle(2)];
  const nearer = around(picture, from, (tint) => apart(tint, own) < apart(tint, floor));
  return nearer && nearer.length > list.length * MORE ? nearer : list;
}
const near = (a: number) => Math.atan2(Math.sin(a), Math.cos(a));

/**
 * The rectangle that these points lie on the sides of: of some things all sides are seen, of most the two at the front.
 * `a`, `b`: from where to where it goes along `turn` and across it.
 */
function rectangle(points: Point[]) {
  let best = { off: Infinity, turn: 0, a: [0, 0] as Point, b: [0, 0] as Point };
  for (let k = 0; k < 45; k++) {
    const turn = (k * Math.PI) / 90;
    const [c, s] = [Math.cos(turn), Math.sin(turn)];
    const as = points.map(([x, y]) => x * c + y * s);
    const bs = points.map(([x, y]) => y * c - x * s);
    const [a, b]: [Point, Point] = [[Math.min(...as), Math.max(...as)], [Math.min(...bs), Math.max(...bs)]];
    const off = as.reduce((sum, v, i) => {
      const w = bs[i] ?? 0;
      return sum + Math.min(v - a[0], a[1] - v, w - b[0], b[1] - w);
    }, 0);
    if (off < best.off) best = { off, turn, a, b };
  }
  return best;
} // prettier-ignore

/**
 * The thing that this pixel shows, in the axes of the body; undefined where its color does not tell it from what is around it.
 * `floor`: the place that a pixel shows, so high over the floor. `eye`: where the camera is. `pressed`: what the finger means
 * without all this.
 */
export function thingAt(picture: Picture, [u, v]: Point, floor: (u: number, v: number, high: number) => Vec | undefined, eye: Vec, pressed: Vec): Thing | undefined {
  const { width } = picture;
  const from = Math.floor(v) * width + Math.floor(u);
  const list = pixelsOf(picture, from);
  if (list.length < FEW) return undefined;
  
  const all = new Set(list);
  const edge = list.filter((k) => [k - 1, k + 1, k - width, k + width].some((n) => !all.has(n)));
  const place = (k: number, high: number) => floor((k % width) + 0.5, Math.floor(k / width) + 0.5, high);
  // In each direction from the camera the nearest point of it is where it stands on the floor, and the farthest is the far
  // edge of its top. The height at which both are the sides of one rectangle is its height.
  const ahead = Math.atan2(pressed[1] - eye[1], pressed[0] - eye[0]);
  const seen = edge.flatMap((k) => {
    const p = place(k, 0);
    return p ? [{ k, way: near(Math.atan2(p[1] - eye[1], p[0] - eye[0]) - ahead), far: Math.hypot(p[0] - eye[0], p[1] - eye[1]) }] : [];
  });
  const ways = seen.map(({ way }) => way);
  const [least, most] = [Math.min(...ways), Math.max(...ways)];
  const columns = Math.max(4, Math.min(COLUMNS, Math.round(Math.sqrt(list.length) / WIDE)));
  const [feet, tops]: [typeof seen, typeof seen] = [[], []];
  for (const one of seen) {
    const column = Math.min(columns - 1, Math.floor(((one.way - least) / (most - least || 1)) * columns));
    if (one.far < (feet[column]?.far ?? Infinity)) feet[column] = one;
    if (one.far > (tops[column]?.far ?? -Infinity)) tops[column] = one;
  }
  const above = most - least > AROUND;
  // In the first and the last direction there is only an upright edge, or a piece of one. And in a direction in which no pixel
  // of its foot happens to lie, the nearest one is of its top, far from those beside it; and the other way round.
  const inner = (points: typeof seen, way: 1 | -1) =>
    points.filter((one, column) => {
      const beside = [points[column - 1], points[column + 1]].map((p) => way * (one.far - (p?.far ?? one.far)));
      return above || (column > 0 && column < columns - 1 && Math.max(...beside) < JUMP);
    });
  let best: ReturnType<typeof rectangle> | undefined;
  let tall = 0;
  for (const high of HEIGHTS) {
    const points = [...(above ? [] : inner(feet, 1).map(({ k }) => place(k, 0))), ...inner(tops, -1).map(({ k }) => place(k, high))];
    const box = rectangle(points.flatMap((p): Point[] => (p ? [[p[0], p[1]]] : [])));
    box.off = box.off / points.length + SQUARE * Math.abs(box.a[1] - box.a[0] - box.b[1] + box.b[0]);
    if (box.off < (best?.off ?? Infinity)) [best, tall] = [box, high];
  }
  if (!best || Math.max(best.a[1] - best.a[0], best.b[1] - best.b[0]) > LONGEST) return undefined;
  const sides = [best.a[1] - best.a[0], best.b[1] - best.b[0]];
  // what is long lies, and from straight above nothing shows a height
  const high = above ? 0 : Math.max(...sides) > 0.06 ? Math.min(tall, ...sides) : tall;
  return { ...middle(best, pressed), high };
} // prettier-ignore

function middle({ turn, a, b }: { turn: number; a: Point; b: Point }, [px, py]: Vec): Omit<Thing, 'high'> {
  const [c, s] = [Math.cos(turn), Math.sin(turn)];
  const to = [px * c + py * s, py * c - px * s];
  const sides = [a, b].map(([low, high], k) => ({ k, low, high, long: high - low }));
  const at = sides.map(({ k, low, high, long }) =>
    long > 0.06 ? Math.max(low + PART, Math.min(high - PART, to[k] ?? 0)) : (low + high) / 2,
  );
  // across the narrow side; of sides alike the one that the wrist turns less for
  const ways = sides.map(({ k, long }) => {
    const way = turn + (k ? 0 : -Math.PI / 2); // along b it is straight left at turn 0
    return { way: way - Math.PI * Math.round(way / Math.PI), long };
  });
  ways.sort((p, q) => (Math.abs(p.long - q.long) > 0.008 ? p.long - q.long : Math.abs(p.way) - Math.abs(q.way)));
  const [x = 0, y = 0] = at;
  return { at: [x * c - y * s, x * s + y * c], turn: ways[0]?.way ?? 0 };
} // prettier-ignore
