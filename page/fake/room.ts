// The made-up room of the fake robot: what its camera and its lidar see from wherever it stands.
import jpeg from 'jpeg-js';
import type { Lens } from '../src/contract/sensors.out.ts';
import { outward, type Place, type Vec } from '../src/robot/shape.ts';

type Box = [x0: number, y0: number, z0: number, x1: number, y1: number, z1: number, r: number, g: number, b: number];
type Color = [number, number, number];
const legs = (x0: number, y0: number, x1: number, y1: number, z: number, t: number, c: Color): Box[] =>
  [[x0, y0], [x1, y0], [x0, y1], [x1, y1]].map(([x = 0, y = 0]) => [x - t, y - t, 0, x + t, y + t, z, ...c]); // prettier-ignore
/** Meters; x to the right of where the robot starts, y ahead of it, z up. */
const ROOM: Box[] = [
  [-2.3, 3.4, 0, .55, 3.5, 2.6, .80, .79, .75], [1.35, 3.4, 0, 2.5, 3.5, 2.6, .80, .79, .75], [.55, 3.4, 2, 1.35, 3.5, 2.6, .80, .79, .75],
  [.2, 5, 0, 1.9, 5.1, 2.6, .55, .56, .56], [-2.3, -1.5, 0, -2.2, 3.5, 2.6, .76, .76, .73], [2.4, -1.5, 0, 2.5, 3.5, 2.6, .80, .79, .75],
  [-2.3, -1.6, 0, 2.5, -1.5, 2.6, .78, .77, .74],
  [-2.2, 3.375, 0, .5, 3.4, .09, .9, .9, .88], [1.4, 3.375, 0, 2.4, 3.4, .09, .9, .9, .88], [.5, 3.36, 0, .56, 3.4, 2.03, .88, .88, .85], [1.34, 3.36, 0, 1.4, 3.4, 2.03, .88, .88, .85],
  [-1.95, 2.25, .1, -.45, 3.05, .42, .30, .37, .42], [-1.95, 2.95, .1, -.45, 3.2, .82, .28, .35, .40], [-.62, 2.2, .1, -.42, 3.12, .6, .27, .34, .39],
  ...legs(-1.8, 2.35, -.52, 3.05, .1, .025, [.25, .18, .12]),
  [.75, 1.75, .7, 1.95, 2.6, .735, .52, .37, .24], ...legs(.8, 1.8, 1.9, 2.55, .7, .028, [.47, .33, .21]),
  [.8, 1.18, .43, 1.2, 1.56, .46, .62, .60, .55], ...legs(.83, 1.21, 1.17, 1.53, .43, .016, [.20, .21, .22]), [.8, 1.16, .46, 1.2, 1.19, .86, .62, .60, .55],
  [-1.15, 1.25, 0, .3, 2.05, .01, .42, .44, .40],
  [-.45, .41, 0, -.25, .57, .22, .62, .47, .31],
]; // prettier-ignore
const BALL = [0.32, 1.15, 0.075, 0.075] as const;

/** Distance along a ray to the nearest thing, which thing (-1 none, 99 the ball), and the axis its side faces. */
function hit(o: Vec, d: Vec, far: number): [number, number, number] {
  let t = far;
  let which = -1;
  let axis = 0;
  // without inner loops and lists: this runs for every point of every picture
  const ox = o[0];
  const oy = o[1];
  const oz = o[2];
  const ix = 1 / (d[0] || 1e-9);
  const iy = 1 / (d[1] || 1e-9);
  const iz = 1 / (d[2] || 1e-9);
  for (let i = 0; i < ROOM.length; i++) {
    const b = ROOM[i] as Box;
    const xa = (b[0] - ox) * ix;
    const xb = (b[3] - ox) * ix;
    const ya = (b[1] - oy) * iy;
    const yb = (b[4] - oy) * iy;
    const za = (b[2] - oz) * iz;
    const zb = (b[5] - oz) * iz;
    const x = Math.min(xa, xb);
    const y = Math.min(ya, yb);
    const z = Math.min(za, zb);
    const near = Math.max(x, y, z);
    if (near > 1e-4 && near < t && near < Math.min(Math.max(xa, xb), Math.max(ya, yb), Math.max(za, zb))) {
      t = near;
      which = i;
      axis = near === x ? 0 : near === y ? 1 : 2;
    }
  }
  const p = [o[0] - BALL[0], o[1] - BALL[1], o[2] - BALL[2]] as const;
  const b = p[0] * d[0] + p[1] * d[1] + p[2] * d[2];
  const c = b * b - (p[0] ** 2 + p[1] ** 2 + p[2] ** 2) + BALL[3] ** 2;
  if (c > 0) {
    const near = -b - Math.sqrt(c);
    if (near > 1e-4 && near < t) [t, which] = [near, 99];
  }
  return [t, which, axis];
}
const noise = (n: number) => {
  const s = Math.sin(n * 127.1) * 43758.5453;
  return s - Math.floor(s);
};

/** Where the robot stands in the room. */
export interface Stand {
  x: number;
  y: number;
  /** radians, counterclockwise */
  heading: number;
  /** height of the middle of the body above the floor */
  height: number;
}
/** A point or a direction of the body (x ahead, y left) in the axes of the room. */
function intoRoom({ x, y, heading, height }: Stand, v: Vec, asPoint: boolean): Vec {
  const [c, s] = [Math.cos(heading), Math.sin(heading)];
  const [ahead, left] = [v[0] * c - v[1] * s, v[0] * s + v[1] * c];
  return asPoint ? [x - left, y + ahead, height + v[2]] : [-left, ahead, v[2]];
}

export const WIDTH = 256;
export const HEIGHT = 160;
export const LENS: Lens = { fx: 168.8, fy: 169.2, cx: 127.5, cy: 79.5, distortion: [0, 0, 0, 0, 0] };

/** Color and depth as the camera gives them. */
export function look(stand: Stand, eye: Place, seed: number): { color: Buffer; depth: Buffer } {
  const from = intoRoom(stand, eye.at, true);
  const axis = (v: Vec) => intoRoom(stand, outward({ at: [0, 0, 0], turn: eye.turn }, v), false);
  const [right, down, ahead] = [axis([1, 0, 0]), axis([0, 1, 0]), axis([0, 0, 1])];
  const rgba = Buffer.alloc(WIDTH * HEIGHT * 4, 255);
  const depth = Buffer.alloc(WIDTH * HEIGHT * 2);
  for (let v = 0; v < HEIGHT; v++)
    for (let u = 0; u < WIDTH; u++) {
      const [X, Y] = [(u - LENS.cx) / LENS.fx, (v - LENS.cy) / LENS.fy];
      const l = 1 / Math.hypot(X, Y, 1);
      const dir: Vec = [
        (right[0] * X + down[0] * Y + ahead[0]) * l,
        (right[1] * X + down[1] * Y + ahead[1]) * l,
        (right[2] * X + down[2] * Y + ahead[2]) * l,
      ];
      let [t, which, side] = hit(from, dir, 30);
      const floor = dir[2] < 0 ? -from[2] / dir[2] : Infinity;
      if (floor < t) [t, which, side] = [floor, -2, 2];
      const at: Vec = [from[0] + dir[0] * t, from[1] + dir[1] * t, from[2] + dir[2] * t];
      const normal: Vec = [0, 0, 0];
      let color: Color = [0.74, 0.74, 0.74];
      if (which === -2) {
        normal[2] = 1;
        const plank = Math.floor(at[0] / 0.115);
        const shade = 0.82 + 0.24 * noise(plank + 31 * Math.floor(at[1] / 1.1 + noise(plank)));
        const seam = Math.abs(at[0] / 0.115 - plank - 0.5) > 0.47 ? 0.6 : 1;
        color = [0.5 * shade * seam, 0.36 * shade * seam, 0.235 * shade * seam];
      } else if (which === 99) {
        for (const k of [0, 1, 2] as const) normal[k] = (at[k] - BALL[k]) / BALL[3];
        color = [0.2, 0.42, 0.48];
      } else if (which >= 0) {
        const b = ROOM[which] as Box;
        color = [b[6], b[7], b[8]];
        normal[side as 0 | 1 | 2] = (dir[side] ?? 0) > 0 ? -1 : 1;
      }
      // light falls in from a window at the left; low corners are darker
      const light: Vec = [-2.15 - at[0], 1.2 - at[1], 1.5 - at[2]];
      const far = Math.hypot(...light);
      const falls = Math.max(0, (normal[0] * light[0] + normal[1] * light[1] + normal[2] * light[2]) / far);
      const corner = which === -2 ? 1 : 0.75 + 0.25 * Math.min(1, at[2] / 0.4);
      const bright =
        which === -1 ? 1 : (0.34 + (0.9 * falls) / (1 + 0.22 * far * far)) * corner * (at[1] > 3.5 ? 0.4 : 1);
      const grain = (noise(u * 3.1 + v * 517.7 + seed) - 0.5) * 6;
      const o = (v * WIDTH + u) * 4;
      for (let i = 0; i < 3; i++)
        rgba[o + i] = Math.max(0, Math.min(255, 255 * Math.sqrt(Math.min(1, (color[i] ?? 0) * bright * 1.25)) + grain));
      const mm = t * l * 1000;
      depth.writeUInt16LE(
        mm > 200 && mm < 8000 && noise(u * 1.7 + v * 91 + seed) > 0.02 ? Math.round(mm) : 0,
        (v * WIDTH + u) * 2,
      );
    }
  return { color: jpeg.encode({ data: rgba, width: WIDTH, height: HEIGHT }, 80).data, depth };
}

/** One turn of the lidar: distances in meters, counterclockwise from ahead; 0 where nothing came back. */
export function turn(
  stand: Stand,
  seat: Place,
  blind: readonly (readonly [number, number])[],
  count: number,
  seed: number,
): Buffer {
  const out = Buffer.alloc(count * 4);
  const from = intoRoom(stand, seat.at, true);
  for (let i = 0; i < count; i++) {
    const a = (i * 2 * Math.PI) / count;
    if (blind.some(([low, high]) => a > low && a < high)) continue;
    const [t] = hit(from, intoRoom(stand, [Math.cos(a), Math.sin(a), 0], false), 12);
    if (t < 12) out.writeFloatLE(t + (noise(i + seed) - 0.5) * 0.008, i * 4);
  }
  return out;
}
/** How far the robot may walk before something stands in its way. */
export const isFree = (x: number, y: number) => x > -2 && x < 2.2 && y > -1.3 && y < 3.2;
