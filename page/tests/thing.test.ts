import { describe, expect, it } from 'vitest';
import { draw, HEIGHT, LENS, WIDTH } from '../fake/room.ts';
import { DEG, handOf, postureAt } from '../src/robot/hand.ts';
import { type Place, place, readUrdf, rolled, type Vec } from '../src/robot/shape.ts';
import { floorAt, seenAt } from '../src/ui/take.ts';
import { type Picture, thingAt } from '../src/ui/thing.ts';
import { Line } from './line.ts';

const FINE = 2.5; // as many points as the robot's camera has
const lens = { ...LENS, fx: LENS.fx * FINE, fy: LENS.fy * FINE, cx: LENS.cx * FINE, cy: LENS.cy * FINE };
const line = new Line();
line.end();
const { robot } = line;
robot.standNow();
const shape = readUrdf(robot.urdf);
const hand = handOf(robot.info, shape);
const { stand } = robot;
/** The camera with the hand pointing so, its jaws there. */
const seatOf = (r: number, high: number, f: number): Place => {
  if (!hand) throw new Error('no arm');
  const q = postureAt(hand, {}, 0, r, high - stand.height, f * DEG);
  const seat = q && place(shape, q).get('camera_color');
  if (!seat) throw new Error('no such posture');
  return seat;
};
const VIEWS = { ahead: seatOf(0.08, 0.2, 150), down: seatOf(0.12, 0.15, 170) };
const COLORS = {
  green: [0.15, 0.6, 0.3],
  wood: [0.85, 0.3, 0.12],
  white: [0.93, 0.93, 0.9],
  black: [0.03, 0.03, 0.03],
  lit: [0.035, 0.5, 0.12],
} as const;
const SHADE: Vec = [0.01, 0.04, 0.02]; // the sides of the last one, which stands under a lamp: dark, and of another tint than its top
const SIZES: Vec[] = [[0.012, 0.012, 0.03], [0.02, 0.02, 0.02], [0.012, 0.02, 0.012]]; // prettier-ignore

function pictureOf(seat: Place, [ahead, left]: [number, number], turn: number, half: Vec, color: readonly [number, number, number]): Picture {
  const box = { at: [stand.x - left, stand.y + ahead, half[2]] as Vec, turn: rolled([0, 0, turn * DEG]), half, color: [...color] as Vec };
  // its top is a thin sheet on a body of the color of the sides
  const sheet = 0.0005;
  const part = (high: number, thick: number, color: Vec) => ({ ...box, at: [box.at[0], box.at[1], high] as Vec, half: [half[0], half[1], thick] as Vec, color });
  const parts = color === COLORS.lit ? [part(half[2] - sheet, half[2] - sheet, SHADE), part(2 * half[2] - sheet, sheet, box.color)] : [box];
  return { data: draw(stand, seat, 1, parts, FINE), width: WIDTH * FINE, height: HEIGHT * FINE };
} // prettier-ignore
const PLACES: [keyof typeof VIEWS, [number, number]][] = [['ahead', [0.2, 0]], ['ahead', [0.25, 0.05]], ['ahead', [0.42, -0.05]], ['down', [0.25, -0.05]]]; // prettier-ignore
// Meters that the middle of the pads, 9 mm wide, must be from the end of the side they close on. In the simulator the block,
// 24 mm wide, is held up to 8 mm beside its middle and lost at 12.
const PAD = 0.003;

/** Presses on a box: at the front edge, in the middle and at the back edge of its top, and on the side at the front. */
function pressed(seat: Place, [ahead, left]: [number, number], turn: number, half: Vec, color: readonly [number, number, number]) {
  const picture = pictureOf(seat, [ahead, left], turn, half, color);
  const floor = (u: number, v: number, high: number) => floorAt(seat, (p) => p[2] + stand.height - high, lens, u, v);
  const [c, s] = [Math.cos(turn * DEG), Math.sin(turn * DEG)];
  // the room has x to the right and y ahead
  const spot = (x: number, y: number, z: number) => seenAt(seat, lens, [ahead + x * half[0] * s + y * half[1] * c, left - x * half[0] * c + y * half[1] * s, z - stand.height]) ?? [0, 0];
  const far = ([x, y]: readonly [number, number]) => x * half[0] * s + y * half[1] * c;
  const corners = ([[1, 1], [1, -1], [-1, 1], [-1, -1]] as const).toSorted((a, b) => far(a) - far(b));
  const [near, back] = [corners[0] ?? [0, 0], corners[3] ?? [0, 0]];
  const high = 2 * half[2];
  // the side that is seen best is the one that faces the robot most
  const side = ([[1, 0], [-1, 0], [0, 1], [0, -1]] as const).toSorted((a, b) => far(a) / Math.hypot(a[0] * half[0], a[1] * half[1]) - far(b) / Math.hypot(b[0] * half[0], b[1] * half[1]))[0] ?? [0, 0];
  const presses = { top: spot(near[0] * 0.85, near[1] * 0.85, high), middle: spot(0, 0, high), back: spot(back[0] * 0.85, back[1] * 0.85, high), low: spot(side[0], side[1], high / 2) };
  return Object.fromEntries(Object.entries(presses).map(([name, [u, v]]) => {
    const means = floor(u, v, 0.02);
    return [name, v < 2 ? null : means && thingAt(picture, [u, v], floor, seat.at, means)];
  }));
} // prettier-ignore

describe('the thing under a finger', () => {
  it.each(Object.entries(COLORS).flatMap(([name, color]) => SIZES.flatMap((half) => [0, 20, 45].map((turn) => [name, turn, half, color] as const))))('%s, turned by %f degrees, half of it %j: the jaws come down around it, wherever it is pressed', (_, turn, half, color) => {
    for (const [view, at] of PLACES)
      for (const [where, thing] of Object.entries(pressed(VIEWS[view], at, turn, half, color))) {
        if (thing === null) continue; // above the picture
        const what = `${view} ${at.join(' ')} ${where}`;
        expect(thing, what).toBeDefined();
        if (!thing) continue;
        if (at[0] > 0.4) {
          // out of reach: the robot steps closer, and the thing is pressed again from there
          expect(Math.hypot(at[0] - thing.at[0], at[1] - thing.at[1]), what).toBeLessThan(0.015);
          continue;
        }
        // along two of its sides
        const off = (thing.turn / DEG - turn) / 90;
        expect(Math.abs(off - Math.round(off)) * 90, `${what}: turned`).toBeLessThan(12);
        // it stands between the open jaws, 54 mm apart, and no farther from the middle of their pads than it can be held
        const [x, y] = [at[0] - thing.at[0], at[1] - thing.at[1]];
        const [c, s] = [Math.cos(thing.turn), Math.sin(thing.turn)];
        const [wide, deep] = Math.round(off) % 2 ? [half[1], half[0]] : [half[0], half[1]];
        expect(Math.abs(y * c - x * s) + wide, `${what}: between the jaws`).toBeLessThan(0.027);
        expect(Math.abs(x * c + y * s), `${what}: on its side`).toBeLessThan(deep - PAD);
      }
  }); // prettier-ignore
  it('is nothing where the floor is pressed, or a thing that the picture shows a part of', () => {
    const seat = VIEWS.ahead;
    const floor = (u: number, v: number, high: number) => floorAt(seat, (p) => p[2] + stand.height - high, lens, u, v);
    const picture = pictureOf(seat, [0.14, 0], 0, [0.02, 0.02, 0.02], COLORS.green);
    for (const spot of [[100, 250], [320, 396]] as const) {
      const means = floor(spot[0], spot[1], 0.02);
      expect(means && thingAt(picture, [...spot], floor, seat.at, means)).toBeUndefined();
    }
  }); // prettier-ignore
});
