// The mark on the floor as the camera sees it: two bars where the jaws come down, the edge of what the hand reaches, and the
// turn of the bars. Numbers only, in the pixels of the picture; take.ts says where the mark is, pickup.tsx draws it.
import type { RobotInfo } from '../contract/http.ts';
import type { Lens } from '../contract/sensors.out.ts';
import { type Angles, landing } from '../robot/hand.ts';
import type { Place, Shape, Vec } from '../robot/shape.ts';
import type { Controls } from './controls.ts';
import { JAWS, seenAt } from './take.ts';

type Point = [u: number, v: number];
export interface Eye {
  controls: Controls;
  info: RobotInfo;
  shape: Shape;
  /** where the camera is now, in the axes of the body */
  seat: Place;
  lens: Lens;
}
export interface Jaws {
  /** the middle between the two bars */
  at: Point;
  /** the line from bar to bar, in radians */
  turn: number;
  apart: number;
  lines: Point[][];
}
export interface Mark {
  at: Point | undefined;
  /** none where the hand cannot come down */
  jaws: Jaws | undefined;
  /** a closed line */
  zone: Point[];
}
const all = <T>(list: (T | undefined)[]): list is T[] => list.every((p) => p !== undefined);
const middle = (points: Point[]): Point =>
  [0, 1].map((k) => points.reduce((sum, p) => sum + (p[k] ?? 0), 0) / points.length) as Point;

/** Where the jaws come down with the arm like this. `high`: seen where they take hold, so many meters over the floor. */
export function jawsSeen({ controls, info, shape, seat, lens }: Eye, q: Angles, high = JAWS): Jaws | undefined {
  const body = controls.standsNow();
  if (!controls.hand || !body) return undefined;
  const lines = landing(controls.hand, info, shape, q, { ...body, height: body.height - high }).map((line) =>
    line.map((p) => seenAt(seat, lens, p)),
  );
  const [a, b] = lines;
  if (!a || !b || !all(a) || !all(b)) return undefined;
  const [m, n] = [middle(a), middle(b)];
  const [dx, dy] = [m[0] - n[0], m[1] - n[1]];
  return { at: middle([m, n]), turn: Math.atan2(dy, dx), apart: Math.hypot(dx, dy), lines: [a, b] };
}
export function markSeen(eye: Eye): Mark {
  const { take } = eye.controls;
  const { at } = take.get();
  // the mark is where the finger was, and that meant the middle of a thing and not the floor behind it
  const seen = ([x, y, z]: Vec) => seenAt(eye.seat, eye.lens, [x, y, z + take.rise()]);
  const over = take.over();
  const zone = take.zone().map(seen);
  return { at: at && seen(at), jaws: over && jawsSeen(eye, over), zone: all(zone) ? zone : [] };
}
/**
 * The line from bar to bar shall stand at this angle in the picture, in radians. Nothing moves by that: the wrist goes
 * there with the next hold.
 */
export function turnBars(eye: Eye, angle: number) {
  const { hand, take } = eye.controls;
  const q = take.over();
  if (!q || !hand?.roll) return;
  const roll = q[hand.roll] ?? 0;
  const [is, then] = [jawsSeen(eye, q), jawsSeen(eye, { ...q, [hand.roll]: roll + 0.2 })];
  if (!is || !then) return;
  const near = (a: number, turn: number) => a - turn * Math.round(a / turn);
  const way = Math.sign(near(then.turn - is.turn, 2 * Math.PI)) || 1;
  // the jaws are alike: the shorter way round
  take.turnTo(roll + way * near(angle - is.turn, Math.PI));
}
