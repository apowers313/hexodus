// Where the hand goes to look at the floor: its camera sees from the near edge of what the hand can take to the floor ahead.
// Calculated from the camera's seat on the hand, its lens and the joints, so that it fits every robot and height of the body.
import type { Lens } from '../contract/sensors.out.ts';
import { type Angles, type Around, between, chain, DEG, type Hand, mix, touches } from '../robot/hand.ts';
import { mul, type Place, place, rolled, type Shape, type Vec } from '../robot/shape.ts';
import { seenAt } from './take.ts';

/** The camera as the page knows it: where it sits, its lens and how high its picture is. */
export interface Camera {
  frame: string;
  lens: Lens;
  high: number;
}
export interface Posture {
  turn: number;
  /** where the hand points, and where the point between the jaws is */
  f: number;
  top: { r: number; z: number };
}
const AHEAD = 0.5; // meters before the middle of the body: as far as the floor shall be seen, where lens and joints allow it
const EDGE = 0.01; // of the picture's height: what shall be seen is at least so far inside
const ROOM = 0.06; // the same where there is a choice: more is of no use, and the arm then goes the shorter way
const SPARE = 0.02; // radians to the end of a joint, so that a servo that gives way does not stand at it
const STEP = 5 * DEG;
const CLEAR = 0.006; // meters from body and legs, more than it must
const YIELDS = [0, 0.01, 0.02, 0.03]; // meters of its near edge that may be out of the picture, if that shows the floor so far ahead
const LOWEST = 0.1; // meters over the floor: the jaws pass over what stands there

/** `near`: the near edge of what the hand can take, straight ahead. Undefined where no posture shows it. */
export function looking(hand: Hand, shape: Shape, q: Angles, around: Around, camera: Camera, near: Vec): Posture | undefined {
  const ahead = { ...q, [hand.yaw]: 0 };
  const seat = place(shape, ahead).get(camera.frame);
  if (!seat || !hand.eye) return undefined; // a camera elsewhere sees what it sees, wherever the hand is
  const was = chain(hand, ahead);
  const { height, pitch } = around.body;
  const floor = (x: number) => x * Math.sin(pitch) - height;
  // the camera sits on the hand: it goes and turns with it
  const seatAt = (c: ReturnType<typeof chain>): Place => {
    const turn = rolled([0, c.f - was.f, 0]);
    const [x, , z] = [seat.at[0] - hand.x - was.wrist.r, 0, seat.at[2] - was.wrist.z];
    const [cos, sin] = [Math.cos(c.f - was.f), Math.sin(c.f - was.f)];
    return { at: [hand.x + c.wrist.r + x * cos + z * sin, seat.at[1], c.wrist.z + z * cos - x * sin], turn: mul(turn, seat.turn) };
  };
  /** How far inside the picture this place of the floor is, in parts of its height; less than nothing outside. */
  const inside = (at: Place, x: number) => {
    const v = seenAt(at, camera.lens, [x, 0, floor(x)])?.[1];
    return v === undefined ? -1 : Math.min(v, camera.high - v) / camera.high;
  };
  const end = (name: string): [number, number] => {
    const [low, high] = hand.limits[name] ?? [0, 0];
    return [low + SPARE, high - SPARE];
  };
  interface Found { at: Vec; c: ReturnType<typeof chain>; seat: Place; way: number } // prettier-ignore
  /** With its three joints at these angles; nothing where the hand does not hang over the floor, its elbow up. */
  const posture = (at: Vec): Found | undefined => {
    const c = chain(hand, angles(at));
    if (at[1] * hand.signs[1] < 0 || Math.cos(c.f) > -0.5 || c.tip.z - floor(hand.x + c.tip.r) < LOWEST) return undefined;
    return { at, c, seat: seatAt(c), way: at.reduce((sum, v, k) => sum + Math.abs(v - (q[hand.tilts[k] ?? ''] ?? 0)), 0) };
  };
  const angles = (at: Vec): Angles => ({ ...ahead, [hand.tilts[0]]: at[0], [hand.tilts[1]]: at[1], [hand.tilts[2]]: at[2] });
  /** All postures around the middle of this one, or of all the joints can do, so many steps each way. */
  const beside = (from: Vec, steps: Vec, by: Vec): Found[] => {
    const [first, second, third] = hand.tilts.map((name, k) =>
      Array.from({ length: 2 * (steps[k] ?? 0) + 1 }, (_, n) => between((from[k] ?? 0) + (n - (steps[k] ?? 0)) * (by[k] ?? 0), end(name))),
    );
    return (first ?? []).flatMap((a) => (second ?? []).flatMap((b) => (third ?? []).flatMap((d) => posture([a, b, d]) ?? [])));
  };
  const middle = hand.tilts.map((name) => mix(...end(name), 0.5)) as Vec;
  const steps = hand.tilts.map((name) => Math.ceil((end(name)[1] - end(name)[0]) / 2 / STEP)) as Vec;
  const all = beside(middle, steps, hand.tilts.map((name, k) => (end(name)[1] - end(name)[0]) / 2 / (steps[k] ?? 1)) as Vec);
  // of the postures that show both places, the one that the arm is nearest to
  const best = (list: Found[], from: number, far: number, least: number) => {
    const good = list.flatMap((one) => {
      const room = Math.min(inside(one.seat, from), inside(one.seat, far), ROOM);
      return room >= least ? [{ ...one, room }] : [];
    });
    good.sort((a, b) => b.room - a.room || a.way - b.way);
    return good.find(({ at }) => !touches(hand, angles(at), around, around.body, CLEAR).size);
  };
  const shows = (from: number, far: number): Posture | undefined => {
    const near = best(all, from, far, -0.05);
    const one = near && best([near, ...beside(near.at, [5, 5, 5], [STEP / 5, STEP / 5, STEP / 5])], from, far, EDGE);
    return one && { turn: 0, f: one.c.f, top: { r: one.c.tip.r, z: one.c.tip.z } };
  };
  for (const less of YIELDS) {
    const both = shows(near[0] + less, AHEAD);
    if (both) return both;
  }
  // else the floor as far ahead as it goes
  for (let far = AHEAD - 0.02; far > near[0]; far -= 0.02) {
    const some = shows(near[0], far);
    if (some) return some;
  }
  return undefined;
} // prettier-ignore
