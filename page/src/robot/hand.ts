// The arm's hand: where it is, how to get it somewhere, and what it must not touch. All sizes come from the robot's drawing.
// This is the page's own check, so that the hand stops softly in front of something. The safety program refuses such orders.
// Meters and radians in the axes of the body. In the upright plane of the arm: r away from the arm's own axis, z up,
// f where the hand points: 0 up, 90 degrees level, 180 down.
import type { RobotInfo } from '../contract/http.ts';
import { inward, outward, place, type Shape, type Vec } from './shape.ts';
import { jointOf, lower } from './words.ts';

export const DEG = Math.PI / 180;
export type Angles = Record<string, number>;
export const between = (v: number, [a, b]: readonly [number, number]) => Math.max(a, Math.min(b, v));
export const mix = (a: number, b: number, t: number) => a + (b - a) * t;

interface Point {
  r: number;
  z: number;
}
/** Height of the body over the floor, and how it leans: to the right, and to the front. */
export interface Body {
  height: number;
  roll: number;
  pitch: number;
}
interface Leg {
  title: string;
  hip: Vec;
  parts: [number, number, number]; // meters: hip, upper and lower part
}
/** What is around the arm at one moment: the body, and where the feet stand under it. */
export interface Around {
  body: Body;
  feet: Vec[];
}
export interface Hand {
  yaw: string;
  tilts: [string, string, string];
  roll: string | undefined;
  /** where the arm's own axis stands, and the height of its shoulder */
  x: number;
  y: number;
  z: number;
  parts: [number, number, number]; // meters: shoulder to elbow, elbow to wrist, wrist to tip
  eye: [number, number] | undefined; // the camera: along the hand, and over it
  signs: [number, number, number];
  limits: Record<string, [number, number]>;
  legs: Leg[];
  boxes: { name: string; low: Vec; high: Vec }[];
  corners: Corner[];
}
/** A corner of what the arm is made of: along its bone, over it and to its left. */
interface Corner {
  bone: number; // 0 upper arm, 1 forearm, 2 hand
  rolls: boolean;
  at: Vec;
}

const MARGIN = 0.01; // meters around the robot's own boxes, for the middle line of the arm
const LONG = 0.02; // half of a side
const CORNER_MARGIN = 0.005; // the same for its corners: what the safety program keeps free
// Meters from the line of a leg at the beginning and end of hip, upper and lower leg. A leg is 44 mm wide and swings while
// it walks, so its line grows thicker to the foot. For the middle line of the arm, and for the corners of what it is made of.
type Room = [number, number][];
const LEG_ROOM: Room = [[0.035, 0.035], [0.035, 0.045], [0.045, 0.055]]; // prettier-ignore
const CORNER_ROOM: Room = [[0.03, 0.03], [0.03, 0.045], [0.045, 0.04]]; // prettier-ignore
const MOST_ROOM = Math.max(...LEG_ROOM.flat(), ...CORNER_ROOM.flat()) ** 2;
const FLOOR = 0.004;
const AT_FLOOR = 'The hand is at the floor';
const KEPT = 0.101; // radians of roll and pitch together that a walk leaves alone; leaning back counts double
const STRAIGHT = 20 * DEG; // a hand that is led never brings its elbow nearer to straight: out of there, in would swing it up
const BENT = 60 * DEG; // less than this, and the hand turns rather than that the elbow goes on opening
const CLEAR = 0.018; // meters to where the arm is refused, the same. The shoulder itself is 20 mm from there
const LOW = 0.03; // with the hand lower than this over the floor the robot walks slowly

/** The arm of this robot, if it is built as the page can lead it: a base that turns, three joints that tilt, all upright at 0. */
export function handOf(info: RobotInfo, shape: Shape | undefined): Hand | undefined {
  if (!shape) return undefined;
  const at0 = place(shape, {});
  const chain = shape.joints.filter((j) => jointOf(info, j.name)?.direct && !jointOf(info, j.name)?.opening);
  const axis = (j: (typeof chain)[number]): Vec => {
    const t = at0.get(j.child)?.turn;
    const row = (k: 0 | 1 | 2) => (t ? t[k][0] * j.axis[0] + t[k][1] * j.axis[1] + t[k][2] * j.axis[2] : 0);
    return [row(0), row(1), row(2)];
  };
  const [yaw, s, e, w, roll, ...more] = chain;
  if (!yaw || !s || !e || !w || more.length) return undefined;
  const where = [yaw, s, e, w].map((j) => at0.get(j.child)?.at ?? [0, 0, 0]) as [Vec, Vec, Vec, Vec];
  const [base, shoulder, elbow, wrist] = where;
  const grip = shape.joints.filter((j) => j.child.endsWith('_tip') && under(shape, j.child, w.child)).at(-1);
  const tip = grip && at0.get(grip.child)?.at;
  const upright = where.every((p) => Math.abs(p[0] - base[0]) < 1e-3 && Math.abs(p[1] - base[1]) < 1e-3);
  const tilts = [s, e, w].map((j) => axis(j)[1]) as [number, number, number];
  if (!tip || !upright || axis(yaw)[2] < 0.99 || tilts.some((a) => Math.abs(a) < 0.99)) return undefined;
  const camera = info.sensors.find((c) => c.kinds.includes('color'))?.frame;
  const eye = camera !== undefined && under(shape, camera, w.child) ? at0.get(camera)?.at : undefined;
  const legs = info.legs.flatMap((leg): Leg[] => {
    const links = leg.joints.map((n) => shape.joints.find((j) => j.name === n)?.child ?? '');
    const foot = shape.joints.filter((j) => j.parent === links[2]).at(-1)?.child ?? '';
    const [hip, a, b, c] = [...links, foot].map((l) => at0.get(l)?.at);
    return hip && a && b && c ? [{ title: `${lower(leg.title)} leg`, hip, parts: [apart(hip, a), apart(a, b), apart(b, c)] }] : [];
  }); // prettier-ignore
  // the gripper at every opening, so that it does not matter for keeping clear; its jaws swing out farthest on the way
  const jaws = info.joints.find((j) => j.direct && j.opening);
  const [closed, open] = jaws?.opening ?? [0, 0];
  const shut = place(shape, jaws ? { [jaws.name]: closed } : {});
  const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
  const boneOf = (link: string) => [s, e, w, roll].filter((j) => j && under(shape, link, j.child)).length - 1; // 3 rolls
  const corners = [0, 0.25, 0.5, 0.75, 1].flatMap((part) => {
    const places = place(shape, jaws ? { [jaws.name]: mix(closed, open, part) } : {});
    // a corner inside another part of the same bone matters to nobody
    const hidden = (p: Vec, own: string) =>
      shape.solids.some(({ link, at: middle, half }) => {
        const to = link !== own && boneOf(link) === boneOf(own) && places.get(link);
        return to && inward(to, p).every((v, i) => Math.abs(v - (middle[i] ?? 0)) < (half[i] ?? 0));
      });
    return shape.solids.flatMap(({ link, at: middle, half }): Corner[] => {
      const to = boneOf(link) >= 0 && places.get(link);
      if (!to || (part && same(to, shut.get(link)))) return [];
      const rolls = boneOf(link) === 3;
      const bone = rolls ? 2 : boneOf(link);
      const from = [shoulder, elbow, wrist][bone] ?? wrist;
      // on long sides one between the corners, too: an edge of the body fits between two
      const [xs, ys, zs] = half.map((h, i) => (h > LONG ? [-h, 0, h] : [-h, h]).map((v) => v + (middle[i] ?? 0)));
      return (xs ?? []).flatMap((x) => (ys ?? []).flatMap((y) => (zs ?? []).flatMap((z): Corner[] => {
        const p = outward(to, [x, y, z]);
        return hidden(p, link) ? [] : [{ bone, rolls, at: [p[2] - from[2], from[0] - p[0], p[1] - from[1]] }];
      }))); // prettier-ignore
    });
  });
  return {
    corners, yaw: yaw.name, tilts: [s.name, e.name, w.name], roll: roll?.name, x: base[0], y: base[1], z: shoulder[2],
    parts: [apart(shoulder, elbow), apart(elbow, wrist), apart(wrist, tip)],
    eye: eye && [eye[2] - wrist[2], wrist[0] - eye[0]],
    signs: tilts, legs, limits: Object.fromEntries(chain.map((j) => [j.name, jointOf(info, j.name)?.limits ?? [0, 0]])),
    // whatever sits still on the body; what moves is the arm itself or a leg
    boxes: shape.solids.flatMap(({ link, at, half }) => {
      const p = fixed(shape, link) ? at0.get(link)?.at : undefined;
      if (!p) return [];
      const middle: Vec = [p[0] + at[0], p[1] + at[1], p[2] + at[2]];
      const by = (k: 0 | 1 | 2, way: number) => middle[k] + way * (half[k] + MARGIN);
      const name = link === shape.root ? "robot's body" : lower(info.sensors.find((c) => c.frame === link)?.title ?? 'robot');
      return [{ name, low: [by(0, -1), by(1, -1), by(2, -1)], high: [by(0, 1), by(1, 1), by(2, 1)] }];
    }),
  }; // prettier-ignore
}
const apart = (a: Vec, b: Vec) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
const above = (shape: Shape, link: string) => shape.joints.find((j) => j.child === link);
const under = (shape: Shape, link: string, top: string): boolean => {
  for (let at: string | undefined = link; at; at = above(shape, at)?.parent) if (at === top) return true;
  return false;
};
/** No joint moves this link against the body. */
const fixed = (shape: Shape, link: string): boolean => {
  for (let j = above(shape, link); j; j = above(shape, j.parent)) if (!j.fixed) return false;
  return true;
};

export function chain(hand: Hand, q: Angles) {
  const [l1, l2, l3] = hand.parts;
  const at = (k: 0 | 1 | 2) => hand.signs[k] * (q[hand.tilts[k]] ?? 0);
  const f1 = at(0);
  const f2 = f1 + at(1);
  const f = f2 + at(2);
  const go = (p: Point, far: number, a: number): Point => ({ r: p.r + far * Math.sin(a), z: p.z + far * Math.cos(a) });
  const shoulder = { r: 0, z: hand.z };
  const elbow = go(shoulder, l1, f1);
  const wrist = go(elbow, l2, f2);
  const eye = hand.eye && go(go(wrist, hand.eye[0], f), hand.eye[1], f - Math.PI / 2);
  return { f1, f2, shoulder, elbow, wrist, eye, middle: go(wrist, l3 / 2, f), knuckle: go(wrist, l3 * 0.6, f), tip: go(wrist, l3, f), f }; // prettier-ignore
}
/** Joint angles that put the tip at r, z pointing along f: both ways to bend the elbow. */
function bends(hand: Hand, r: number, z: number, f: number): [number, number, number][] {
  const [l1, l2, l3] = hand.parts;
  const x = r - l3 * Math.sin(f);
  const y = z - hand.z - l3 * Math.cos(f);
  const c = (x * x + y * y - l1 * l1 - l2 * l2) / (2 * l1 * l2);
  if (Math.abs(c) > 1) return [];
  return [-1, 1].map((side) => {
    const b = side * Math.acos(c);
    const f1 = Math.atan2(x, y) - Math.atan2(l2 * Math.sin(b), l1 + l2 * Math.cos(b));
    return [f1 * hand.signs[0], b * hand.signs[1], (f - f1 - b) * hand.signs[2]];
  });
}

// ---------------------------------------------------------------- what is around the arm

/** Every leg from its hip to its foot, as the angles of its joints have it. */
export function linesOf(shape: Shape, info: RobotInfo, angles: Angles): Vec[][] {
  const places = place(shape, angles);
  return info.legs.map((leg) => {
    const links = leg.joints.map((n) => shape.joints.find((j) => j.name === n)?.child ?? '');
    const foot = shape.joints.filter((j) => j.parent === links.at(-1)).at(-1)?.child ?? '';
    return [...links, foot].flatMap((link) => (places.has(link) ? [places.get(link)?.at ?? [0, 0, 0]] : []));
  });
}
/** Where the feet are, and height and tilt of the body over them; undefined while not all feet stand on one floor. */
export function standing(shape: Shape, info: RobotInfo, angles: Angles): Around | undefined {
  const feet = linesOf(shape, info, angles).flatMap((leg) => leg.slice(-1));
  if (feet.length < 3) return undefined;
  const mean = (k: 0 | 1 | 2) => feet.reduce((sum, p) => sum + p[k], 0) / feet.length;
  const m: Vec = [mean(0), mean(1), mean(2)];
  const sum = (i: 0 | 1 | 2, k: 0 | 1 | 2) => feet.reduce((all, p) => all + (p[i] - m[i]) * (p[k] - m[k]), 0);
  const [xx, xy, yy, xz, yz] = [sum(0, 0), sum(0, 1), sum(1, 1), sum(0, 2), sum(1, 2)];
  const size = xx * yy - xy * xy;
  if (size < 1e-9) return undefined;
  const a = (xz * yy - yz * xy) / size;
  const b = (yz * xx - xz * xy) / size;
  const c = m[2] - a * m[0] - b * m[1];
  if (feet.some((p) => Math.abs(p[2] - (a * p[0] + b * p[1] + c)) > 0.003)) return undefined;
  const up = 1 / Math.hypot(a, b, 1);
  return { feet, body: { height: -c * up, roll: Math.atan2(-b, 1), pitch: Math.atan2(a * up, Math.hypot(b * up, up)) } };
} // prettier-ignore

/** How high a point is over the floor. */
const overFloor = (p: Vec, b: Body) => p[2] + b.height - p[0] * Math.sin(b.pitch) + p[1] * Math.sin(b.roll);

type Line = [Vec, Vec];
/** Hip, knee and foot of a leg whose foot stays on the floor while the body goes from `was` to `now`. */
export function legLines(leg: Leg, foot: Vec, was: Body, now: Body): Line[] {
  const [hipPart, a, b] = leg.parts;
  const f: Vec = [foot[0], foot[1], foot[2] + overFloor(foot, was) - overFloor(foot, now)];
  const far = Math.hypot(f[0] - leg.hip[0], f[1] - leg.hip[1]) || 1e-6;
  const [cos, sin] = [(f[0] - leg.hip[0]) / far, (f[1] - leg.hip[1]) / far];
  const at = (r: number, z: number): Vec => [leg.hip[0] + r * cos, leg.hip[1] + r * sin, leg.hip[2] + z];
  const [dx, dz] = [far - hipPart, f[2] - leg.hip[2]];
  const long = Math.max(1e-6, Math.hypot(dx, dz));
  const lift = Math.atan2(dz, dx) + Math.acos(between((a * a + long * long - b * b) / (2 * a * long), [-1, 1]));
  const knee = at(hipPart + a * Math.cos(lift), a * Math.sin(lift));
  return [[at(0, 0), at(hipPart, 0)], [at(hipPart, 0), knee], [knee, f]]; // prettier-ignore
}

/** The points of hand and forearm that are checked. */
export function pointsOf(hand: Hand, q: Angles): Vec[] {
  const c = chain(hand, q);
  const turn = q[hand.yaw] ?? 0;
  const half = { r: (c.elbow.r + c.wrist.r) / 2, z: (c.elbow.z + c.wrist.z) / 2 };
  return [c.elbow, half, c.wrist, c.eye ?? c.wrist, c.middle, c.knuckle, c.tip].map((p) => [
    hand.x + p.r * Math.cos(turn), hand.y + p.r * Math.sin(turn), p.z,
  ]); // prettier-ignore
}
function cornersOf(hand: Hand, q: Angles): Vec[] {
  const c = chain(hand, q);
  const [turn, roll] = [q[hand.yaw] ?? 0, (hand.roll && q[hand.roll]) || 0];
  const [cos, sin] = [Math.cos(turn), Math.sin(turn)];
  return hand.corners.map(({ bone, rolls, at: [far, up, left] }) => {
    const from = [c.shoulder, c.elbow, c.wrist][bone] ?? c.wrist;
    const f = [c.f1, c.f2, c.f][bone] ?? c.f;
    const [rc, rs] = rolls ? [Math.cos(roll), Math.sin(roll)] : [1, 0];
    const [over, aside] = [up * rc + left * rs, left * rc - up * rs];
    const r = from.r + far * Math.sin(f) - over * Math.cos(f);
    return [hand.x + r * cos - aside * sin, hand.y + r * sin + aside * cos, from.z + far * Math.cos(f) + over * Math.sin(f)];
  });
} // prettier-ignore
export const lowest = (hand: Hand, q: Angles, body: Body) =>
  Math.min(...cornersOf(hand, q).map((p) => overFloor(p, body)));
export const handLow = (hand: Hand, q: Angles, body: Body) => lowest(hand, q, body) < LOW;

const LANDING = 0.5; // meters along the hand: farther than this the floor is not what it is led to
/**
 * Where the open jaws come down when the hand goes on the way that it points: two short lines on the floor, as far apart as
 * the jaws and turned as they are. In the axes of the body; nothing while the hand does not point at the floor.
 */
export function landing(hand: Hand, info: RobotInfo, shape: Shape, q: Angles, body: Body): Line[] {
  const grip = info.joints.find((j) => j.direct && j.opening);
  const link = shape.joints.find((j) => j.name === hand.roll)?.child ?? '';
  const palm = place(shape, q).get(link);
  if (!grip?.opening || !palm) return [];
  // the jaw is what reaches farthest along the hand; its inner side is what matters
  const open = place(shape, { ...q, [grip.name]: grip.opening[1] });
  const parts = shape.solids.flatMap((s) => {
    const to = under(shape, s.link, link) && open.get(s.link);
    if (!to) return [];
    const [, y, z] = inward(palm, outward(to, s.at));
    return [{ end: z + s.half[2], inner: Math.abs(y) - s.half[1] }];
  });
  const jaw = parts.sort((a, b) => b.end - a.end)[0];
  if (!jaw || jaw.inner < 0.005) return [];
  const down = (x: number, y: number): Vec | undefined => {
    const [from, next] = [outward(palm, [x, y, jaw.end]), outward(palm, [x, y, jaw.end + 1])];
    const falls = overFloor(from, body) - overFloor(next, body);
    const far = overFloor(from, body) / falls;
    if (falls < 0.1 || far > LANDING) return undefined;
    return from.map((v, k) => v + ((next[k] ?? 0) - v) * far) as Vec;
  };
  return [1, -1].flatMap((side): Line[] => {
    const [a, b] = [-0.014, 0.014].map((x) => down(x, side * jaw.inner)); // longer than the jaw is wide, to be seen
    return a && b ? [[a, b]] : [];
  });
}

/** What the arm would touch, and how deep; with `wide`, also what it comes nearer to than that. */
export function touches(hand: Hand, q: Angles, around: Around, body: Body = around.body, wide = 0): Map<string, number> {
  const deepest = new Map<string, number>();
  const see = (part: string, deep: number) => {
    if (deep + wide > (deepest.get(part) ?? 0)) deepest.set(part, deep + wide);
  };
  const lines = hand.legs.flatMap((leg, i) =>
    legLines(leg, around.feet[i] ?? leg.hip, around.body, body).map(([a, b], k) => {
      const d: Vec = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
      return { part: `The hand would hit the ${leg.title}`, k, a, d, long: d[0] ** 2 + d[1] ** 2 + d[2] ** 2 || 1 };
    }),
  );
  const boxes = hand.boxes.map(({ name, ...box }) => ({ ...box, part: `The hand would hit the ${name}` }));
  // nothing but the hand is higher; this runs a thousand times for one step of a hand that is barred
  const top = Math.max(...boxes.map((b) => b.high[2]), ...lines.map((l) => l.a[2] + Math.max(0, l.d[2]) + Math.sqrt(MOST_ROOM))) + wide;
  const most = (Math.sqrt(MOST_ROOM) + wide) ** 2;
  const floor = (p: Vec) => {
    see(AT_FLOOR, FLOOR - overFloor(p, body));
  };
  const solid = (p: Vec, less: number) => {
    for (const { part, low, high } of boxes) {
      const aside = Math.min(p[0] - low[0], high[0] - p[0], p[1] - low[1], high[1] - p[1]);
      see(part, Math.min(aside, p[2] < low[2] ? 0.05 : high[2] - p[2]) - less); // nor from below
    }
  };
  const swing = (p: Vec, room: Room) => {
    for (const { part, k, a, d, long } of lines) {
      const [x, y, z] = [p[0] - a[0], p[1] - a[1], p[2] - a[2]];
      const t = Math.max(0, Math.min(1, (x * d[0] + y * d[1] + z * d[2]) / long));
      const far = (x - t * d[0]) ** 2 + (y - t * d[1]) ** 2 + (z - t * d[2]) ** 2;
      if (far > most) continue;
      const [thick, end] = room[k] ?? [0, 0];
      see(part, mix(thick, end, t) - Math.sqrt(far));
    }
  };
  for (const p of cornersOf(hand, q)) {
    floor(p);
    if (p[2] > top) continue;
    solid(p, MARGIN - CORNER_MARGIN);
    swing(p, CORNER_ROOM);
  }
  for (const p of pointsOf(hand, q)) {
    floor(p);
    if (p[2] > top) continue;
    solid(p, 0);
    swing(p, LEG_ROOM);
  }
  return deepest;
} // prettier-ignore
const TOUCH = /^The hand (would hit|is at)/;
/** The words for what this change brings the hand into, or deeper into; empty when nothing. */
export function worse(hand: Hand, to: Angles, from: Angles, around: Around, body = around.body, before = body): string {
  const now = touches(hand, to, around, body);
  if (!now.size) return '';
  const was = touches(hand, from, around, before);
  return [...now].find(([part, deep]) => deep > (was.get(part) ?? 0) + 1e-6)?.[0] ?? '';
}
/**
 * What a walk would bring the hand into, deeper than now, by the way it leads the body. The legs cannot walk in every pose
 * they can stand in: a walk leads a body that leans more than KEPT toward level and toward the middle of its height, how
 * far depends on the walk. So all the way is looked at. test_legged.py holds the gait to it.
 */
export function sinks(hand: Hand, q: Angles, around: Around, body: Body, middle: number): string {
  if (Math.abs(body.roll) + Math.max(body.pitch, -2 * body.pitch) <= KEPT) return '';
  const height = Math.min(body.height, middle);
  for (const roll of [body.roll, 0])
    for (const pitch of [body.pitch, 0]) {
      const hits = worse(hand, q, q, around, { height, roll, pitch }, body);
      if (hits) return hits;
    }
  return '';
}

// ---------------------------------------------------------------- how the hand goes

export interface Next {
  q?: Angles;
  /** why it does not go on */
  why?: string;
}
const near = (a: number) => Math.atan2(Math.sin(a), Math.cos(a));
/**
 * How unnatural a posture is, for a hand that is asked to point along f: the elbow nearly straight, the arm close to body
 * or legs, the hand turned away. Each counts the more the worse it is, so the hand turns only as far as the other two need
 * it, and back when they no longer do. `side`: where the elbow belongs.
 */
function strain(hand: Hand, q: Angles, f: number, side: number, around: Around): number {
  const c = chain(hand, q);
  const close = [...touches(hand, q, around, around.body, CLEAR)].map(([part, deep]) => (part === AT_FLOOR ? 0 : deep));
  return (
    ((c.f - f) / 2) ** 2 + Math.max(0, 1 - (side * (c.f2 - c.f1)) / BENT) ** 2 + (Math.max(0, ...close) / CLEAR) ** 2
  );
}
/** One small step of the hand, in the posture with the least strain. `firm`: somebody tilts it, and it points along f if it can. */
function handStep(hand: Hand, title: (joint: string) => string, q: Angles, step: Point, f: number, around: Around, dt: number, firm = false): Next {
  const c = chain(hand, q);
  const most = 90 * DEG * dt;
  const turn = 60 * DEG * dt;
  const elbow = c.f2 - c.f1;
  // a bent elbow stays on its side; a straight one bends up, whichever way the hand is led
  const side = Math.abs(elbow) < STRAIGHT ? (c.tip.r + step.r < 0 ? -1 : 1) : Math.sign(elbow);
  let why = 'Arm at full reach';
  const ways = [between(f, [c.f - turn, c.f + turn])];
  for (let k = -6; k <= 6; k++) ways.push(c.f + (k / 6) * turn);
  for (const part of [1, 0.5, 0.25, 0.1, 0.03]) {
    const tries: { to: Angles; strain: number }[] = [];
    for (const way of ways)
      for (const bend of bends(hand, c.tip.r + step.r * part, c.tip.z + step.z * part, way)) {
        const to = { ...q };
        hand.tilts.forEach((n, k) => (to[n] = (q[n] ?? 0) + near((bend[k] ?? 0) - (q[n] ?? 0))));
        if (hand.tilts.some((n) => Math.abs((to[n] ?? 0) - (q[n] ?? 0)) > most)) continue;
        // an elbow that is straighter already, as at Straight up, goes as before until it is out of there
        if (Math.abs(to[hand.tilts[1]] ?? 0) < STRAIGHT && Math.abs(elbow) >= STRAIGHT) continue;
        const end = hand.tilts.find((n) => (to[n] ?? 0) !== between(to[n] ?? 0, hand.limits[n] ?? [0, 0]));
        if (!end) tries.push({ to, strain: firm ? Math.abs(way - f) : strain(hand, to, f, side, around) });
        else if (!TOUCH.test(why)) why = `${title(end)} is at its limit`;
      }
    for (const { to } of tries.sort((a, b) => a.strain - b.strain)) {
      const hits = worse(hand, to, q, around);
      if (!hits) return { q: to };
      // an arm that could go on but for the floor is at the floor, whatever else is near
      if (!TOUCH.test(why) || hits === AT_FLOOR) why = hits;
      // led down, it ends at the floor in the direction that it has: laid flatter it would come lower, and onto the thing
      if (hits === AT_FLOOR && step.z < 0) break;
    }
  }
  return { why };
} // prettier-ignore
/**
 * A step of the hand that goes along the edge of its reach where the straight way is barred. Every step still goes some
 * way in the direction that was asked for, so Down never lifts. What the hand would touch bars it for good.
 */
export function slide(hand: Hand, title: (joint: string) => string, q: Angles, step: Point, f: number, around: Around, dt: number, firm = false): Next {
  const first = handStep(hand, title, q, step, f, around, dt, firm);
  // led down and aside at once, it goes on along the floor
  if (first.why === AT_FLOOR && step.z < 0 && step.r)
    return { ...handStep(hand, title, q, { r: step.r, z: 0 }, f, around, dt, firm), why: AT_FLOOR };
  if (first.q || (!step.r && !step.z) || TOUCH.test(first.why ?? '')) return first;
  // of two ways round, the one that brings the hand over the middle of its reach comes first
  const at = chain(hand, q).tip.r;
  const off = (p: Point) => Math.abs(at + p.r - hand.parts[0] - hand.parts[1]);
  for (const a of [20, 40, 60, 80]) {
    const [c, n] = [Math.cos(a * DEG), Math.sin(a * DEG)];
    const ways = [
      { r: step.r * c - step.z * n, z: step.r * n + step.z * c },
      { r: step.r * c + step.z * n, z: step.z * c - step.r * n },
    ].sort((x, y) => off(x) - off(y));
    for (const way of ways) {
      const next = handStep(hand, title, q, way, f, around, dt, firm);
      if (next.q) return next;
    }
  }
  return first;
} // prettier-ignore

/** Where the tip shall be: `turn` of the arm seen from above, how far from its axis and how high. */
export interface Aim {
  turn?: number;
  r: number;
  z: number;
}
const DRAG = 0.12; // meters a second
const SWING = 60 * DEG; // and this for an arm that is drawn in
/** The piece of the way to there that a dragged hand goes in `dt` seconds. */
export function toward(hand: Hand, q: Angles, to: Aim, dt: number): Required<Aim> {
  const { tip } = chain(hand, q);
  const [r, z] = [to.r - tip.r, to.z - tip.z];
  const k = Math.min(1, (DRAG * dt) / Math.max(Math.hypot(r, z), 1e-9));
  const most = Math.min(SWING, DRAG / Math.max(Math.abs(tip.r), 1e-3)) * dt;
  const yaw = q[hand.yaw] ?? 0;
  return { turn: between((to.turn ?? yaw) - yaw, [-most, most]), r: r * k, z: z * k };
}
/** A point in the axes of the body as the arm gets there. Behind its axis it may reach over its back instead of turning. */
export function aimAt(hand: Hand, q: Angles, [x, y, z]: Vec): Required<Aim> {
  const yaw = q[hand.yaw] ?? 0;
  const [dx, dy] = [x - hand.x, y - hand.y];
  const r = Math.hypot(dx, dy);
  if (r < 0.01) return { turn: yaw, r: 0, z }; // over its own axis every way is right
  const off = near(Math.atan2(dy, dx) - yaw);
  return Math.abs(off) <= Math.PI / 2 ? { turn: yaw + off, r, z } : { turn: yaw + near(off + Math.PI), r: -r, z };
}
/**
 * How far the hand can tilt about the point between its jaws where that point is now: the least and the most direction, around
 * the one it has. The elbow keeps its side, no joint passes its end, and nothing comes nearer to what the arm must not touch.
 */
export function leans(hand: Hand, q: Angles, around: Around): [number, number] {
  const c = chain(hand, q);
  const side = Math.sign(c.f2 - c.f1) || 1;
  const free = (f: number) =>
    bends(hand, c.tip.r, c.tip.z, f).some((bend) => {
      const to = { ...q };
      hand.tilts.forEach((n, k) => (to[n] = (q[n] ?? 0) + near((bend[k] ?? 0) - (q[n] ?? 0))));
      if (Math.sign(chain(hand, to).f2 - chain(hand, to).f1) === -side) return false;
      if (hand.tilts.some((n) => (to[n] ?? 0) !== between(to[n] ?? 0, hand.limits[n] ?? [0, 0]))) return false;
      return !worse(hand, to, q, around);
    });
  const end = (way: number) => {
    let f = c.f;
    while (Math.abs(f - c.f) < Math.PI && free(f + way * 2 * DEG)) f += way * 2 * DEG;
    return f;
  };
  return [end(-1), end(1)];
}
/** Where the tip is, in the axes of the body. `past`: so far beyond it, along the hand. */
export function tipOf(hand: Hand, q: Angles, past = 0): Vec {
  const { tip, f } = chain(hand, q);
  const [yaw, r] = [q[hand.yaw] ?? 0, tip.r + past * Math.sin(f)];
  return [hand.x + r * Math.cos(yaw), hand.y + r * Math.sin(yaw), tip.z + past * Math.cos(f)];
}
/** The same step as a robot that is led: the base turns, the other joints follow the tip. `why`: what bars it. */
export function lead(hand: Hand, title: (joint: string) => string, q: Angles, to: Required<Aim>, f: number, around: Around, dt: number): Required<Next> {
  const way = toward(hand, q, to, dt);
  let [now, why] = [q, ''];
  if (Math.abs(way.turn) > 1e-5) {
    const turn = between((q[hand.yaw] ?? 0) + way.turn, hand.limits[hand.yaw] ?? [0, 0]);
    const next = { ...q, [hand.yaw]: turn };
    why = worse(hand, next, q, around);
    if (!why) now = next;
    if (!why && Math.abs(turn - (q[hand.yaw] ?? 0)) < 1e-6) why = `${title(hand.yaw)} is at its limit`;
  }
  if (Math.hypot(way.r, way.z, way.turn) < 1e-5) return { q: now, why }; // an arm that is only turned keeps clear, too
  const next = slide(hand, title, now, way, f, around, dt);
  return { q: next.q ?? now, why: next.why ?? why };
} // prettier-ignore

/** The way to a stored position: straight in the joints; when that would touch something, by way of the raised arm. */
export function wayTo(hand: Hand | undefined, from: Angles, pose: Angles, around: Around | undefined): { way?: Angles[]; why?: string } {
  const to = { ...from, ...pose };
  if (!hand || !around) return { way: [to] };
  const clear = (a: Angles, b: Angles) => {
    let last = a;
    for (let k = 1; k <= 24; k++) {
      const at = Object.fromEntries(Object.keys(a).map((n) => [n, mix(a[n] ?? 0, b[n] ?? 0, k / 24)]));
      const hits = worse(hand, at, last, around);
      if (hits) return hits;
      last = at;
    }
    return '';
  };
  const hits = clear(from, to);
  if (!hits) return { way: [to] };
  const up = { ...from, ...Object.fromEntries(hand.tilts.map((n) => [n, 0])) };
  return clear(from, up) || clear(up, to) ? { why: `${hits}. Raise the hand first.` } : { way: [up, to] };
} // prettier-ignore

/** Where the camera looks: how far to the left of straight ahead, in degrees; undefined when it looks up or down. */
export function looksAside(info: RobotInfo, shape: Shape, angles: Angles): number | undefined {
  const camera = info.sensors.find((s) => s.kinds.includes('color'));
  const eye = camera && place(shape, angles).get(camera.frame);
  if (!eye) return undefined;
  const ahead = inward({ ...eye, at: [0, 0, 0] }, [1, 0, 0]);
  const left = inward({ ...eye, at: [0, 0, 0] }, [0, 1, 0]);
  return Math.hypot(ahead[2], left[2]) < 0.3 ? undefined : Math.atan2(left[2], ahead[2]) / DEG;
}
