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
const ARC = 80 * DEG; // how far the elbow is bent wherever the hand is led: one arc, that tips about the shoulder as a whole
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
/** Where the feet are, and height and tilt of the body over them; undefined while not all feet stand on one floor, `even` to so many meters. */
export function standing(shape: Shape, info: RobotInfo, angles: Angles, even = 0.003): Around | undefined {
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
  if (feet.some((p) => Math.abs(p[2] - (a * p[0] + b * p[1] + c)) > even)) return undefined;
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

/** The lines of the legs under this body; kept while nothing stands otherwise. */
const legsNow = new WeakMap<Around, { body: Body; lines: LegLine[] }>();
interface LegLine { part: string; k: number; a: Vec; d: Vec; long: number; low: Vec; high: Vec } // prettier-ignore
function linesOfLegs(hand: Hand, around: Around, body: Body): LegLine[] {
  const known = legsNow.get(around);
  if (known?.body === body) return known.lines;
  const lines = hand.legs.flatMap((leg, i) =>
    legLines(leg, around.feet[i] ?? leg.hip, around.body, body).map(([a, b], k): LegLine => {
      const d: Vec = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
      const room = (way: number) =>
        a.map((v, n) => way * (Math.max(way * v, way * (b[n] ?? 0)) + Math.sqrt(MOST_ROOM))) as Vec;
      return {
        part: `The hand would hit the ${leg.title}`,
        k,
        a,
        d,
        long: d[0] ** 2 + d[1] ** 2 + d[2] ** 2 || 1,
        low: room(-1),
        high: room(1),
      };
    }),
  );
  legsNow.set(around, { body, lines });
  return lines;
}

/** What the arm would touch, and how deep; with `wide`, also what it comes nearer to than that. */
export function touches(hand: Hand, q: Angles, around: Around, body: Body = around.body, wide = 0): Map<string, number> {
  const deepest = new Map<string, number>();
  const see = (part: string, deep: number) => {
    if (deep + wide > (deepest.get(part) ?? 0)) deepest.set(part, deep + wide);
  };
  const [corners, points] = [cornersOf(hand, q), pointsOf(hand, q)];
  // only what the arm can come near to at all: this runs a thousand times for one step of a hand that is barred
  const [low, high]: [Vec, Vec] = [[9, 9, 9], [-9, -9, -9]];
  for (const list of [corners, points])
    for (const p of list)
      for (const k of [0, 1, 2] as const) {
        if (p[k] < low[k]) low[k] = p[k];
        if (p[k] > high[k]) high[k] = p[k];
      }
  const meets = (from: Vec, to: Vec) =>
    ([0, 1, 2] as const).every((k) => to[k] + wide > low[k] && from[k] - wide < high[k]);
  const thick = Math.sqrt(MOST_ROOM);
  const lines = linesOfLegs(hand, around, body).filter((l) => meets(l.low, l.high));
  // nor is the arm clear of a box that it is under
  const boxes = hand.boxes.flatMap(({ name, low, high }) =>
    meets([low[0], low[1], -9], high) ? [{ part: `The hand would hit the ${name}`, low, high }] : [],
  );
  const most = (thick + wide) ** 2;
  let lowest = Infinity;
  const floor = (p: Vec) => {
    lowest = Math.min(lowest, overFloor(p, body));
  };
  const solid = (p: Vec, less: number) => {
    for (const { part, low, high } of boxes) {
      if (p[2] > high[2] + wide) continue;
      const aside = Math.min(p[0] - low[0], high[0] - p[0], p[1] - low[1], high[1] - p[1]);
      see(part, Math.min(aside, p[2] < low[2] ? 0.05 : high[2] - p[2]) - less); // nor from below
    }
  };
  const swing = (p: Vec, room: Room) => {
    for (const { part, k, a, d, long, high } of lines) {
      if (p[2] > high[2] + wide) continue;
      const [x, y, z] = [p[0] - a[0], p[1] - a[1], p[2] - a[2]];
      const t = Math.max(0, Math.min(1, (x * d[0] + y * d[1] + z * d[2]) / long));
      const far = (x - t * d[0]) ** 2 + (y - t * d[1]) ** 2 + (z - t * d[2]) ** 2;
      if (far > most) continue;
      const [from, end] = room[k] ?? [0, 0];
      see(part, mix(from, end, t) - Math.sqrt(far));
    }
  };
  for (const p of corners) {
    floor(p);
    solid(p, MARGIN - CORNER_MARGIN);
    swing(p, CORNER_ROOM);
  }
  for (const p of points) {
    floor(p);
    solid(p, 0);
    swing(p, LEG_ROOM);
  }
  see(AT_FLOOR, FLOOR - lowest);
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
 * Where the hand points by itself with its tip at r, z: the elbow keeps its bend and the wrist is over the line from the
 * shoulder to the tip, so the hand comes down from above, as from a crane. Only where that bend does not reach does the
 * elbow open, and only right at the shoulder does it close.
 */
export function arc(hand: Hand, r: number, z: number, side = 1): number {
  const [l1, l2, l3] = hand.parts;
  const span = (bend: number) => Math.sqrt(l1 * l1 + l2 * l2 + 2 * l1 * l2 * Math.cos(bend)); // shoulder to wrist
  const far = Math.max(1e-6, Math.hypot(r, z - hand.z));
  const most = Math.max(...(hand.limits[hand.tilts[1]] ?? [0, 0]).map(Math.abs));
  const long = between(between(span(ARC), [Math.abs(far - l3), far + l3]), [span(most), l1 + l2]);
  const over = Math.acos(between((far * far + long * long - l3 * l3) / (2 * far * long), [-1, 1]));
  const at = Math.atan2(r, z - hand.z) - side * over;
  const f = Math.atan2(r - long * Math.sin(at), z - hand.z - long * Math.cos(at));
  return f < -Math.PI / 2 ? f + 2 * Math.PI : f; // down and a little inward is more than 180, not less than -180
}
/** A bent elbow stays on its side; a straight one bends up, whichever way the hand is led. */
const sideOf = (elbow: number) => (elbow < -STRAIGHT ? -1 : 1);
/**
 * How far a posture is from the one that is asked for, and how close the arm comes to body or legs. Each counts the more the
 * worse it is, so the hand turns away from f only as far as the room needs it, and back when it no longer does.
 */
function strain(hand: Hand, q: Angles, f: number, side: number, around: Around): number {
  const c = chain(hand, q);
  const close = [...touches(hand, q, around, around.body, CLEAR)].map(([part, deep]) => (part === AT_FLOOR ? 0 : deep));
  // elbow or wrist under the line from the shoulder to the tip: an arm that leaves Straight up so would fold the wrong way
  const under = near(c.f - Math.atan2(c.tip.r, c.tip.z - hand.z)) * side < -1e-6;
  const wrong = (side * (c.f2 - c.f1) < 0 ? 4 : 0) + (under ? 0.1 : 0);
  return near(c.f - f) ** 2 + (Math.max(0, ...close) / CLEAR) ** 2 + wrong;
}
/** One small step of the hand, in the posture with the least strain. `firm`: somebody tilts it, and it points along f if it can. */
function handStep(hand: Hand, title: (joint: string) => string, q: Angles, step: Point, f: number, around: Around, dt: number, firm = false): Next {
  const c = chain(hand, q);
  const most = 90 * DEG * dt;
  const turn = 60 * DEG * dt;
  const elbow = c.f2 - c.f1;
  const side = sideOf(elbow);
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
/** How fast: the hand in meters a second, and the base in radians. */
export interface Pace {
  pace: number;
  swing: number;
  /** only to places that the arm has in its arc: for a hand that is pushed, whose place is never the same twice */
  arc?: boolean;
}
/** The piece of the way to there that a dragged hand goes in `dt` seconds. */
export function toward(
  hand: Hand,
  q: Angles,
  to: Aim,
  dt: number,
  { pace, swing }: Pace = { pace: DRAG, swing: SWING },
): Required<Aim> {
  const { tip } = chain(hand, q);
  const [r, z] = [to.r - tip.r, to.z - tip.z];
  const k = Math.min(1, (pace * dt) / Math.max(Math.hypot(r, z), 1e-9));
  const most = Math.min(swing, pace / Math.max(Math.abs(tip.r), 1e-3)) * dt;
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
// ---------------------------------------------------------------- down to the floor

/** The way of a hand that takes something from the floor: turned to it, over it, and down along the line that it points. */
export interface Descent {
  turn: number;
  /** where the hand points all the way down */
  f: number;
  /** where the point between the jaws is over the place, and where it is when the jaws are at the floor */
  top: Point;
  low: Point;
}
/** The arm with its tip at r, z pointing along f, elbow up and no joint past its end; undefined where there is none. */
export function postureAt(hand: Hand, q: Angles, turn: number, r: number, z: number, f: number): Angles | undefined {
  for (const bend of bends(hand, r, z, f)) {
    const to = { ...q, [hand.yaw]: turn };
    hand.tilts.forEach((n, k) => (to[n] = near(bend[k] ?? 0)));
    if ((to[hand.tilts[1]] ?? 0) * hand.signs[1] < 0) continue;
    if (hand.tilts.every((n) => to[n] === between(to[n] ?? 0, hand.limits[n] ?? [0, 0]))) return to;
  }
  return undefined;
}
/**
 * The way down to a place on the floor, in the axes of the body. The hand stands `high` over the floor, pointing as its arc
 * has it there and turned by `trim`, so that the line it points along meets the floor at the place. It then goes down that
 * line without tilting. So what the camera on the hand shows under the jaws is what they close on. A sentence where the arm
 * cannot do that: the place is out of reach, or body or legs are in the way. `through`: so high over the place the line goes
 * through it, not on the floor itself. The hand leans, so at the height of its jaws it would else be short of the place.
 * `upright`: straight down and up instead, still leaning. What is put down then stays over its place all the way, so that it
 * comes into a cup from above its rim, and falls into it also when the jaws open late.
 */
export function descent(
  hand: Hand,
  q: Angles,
  [x, y]: Vec,
  around: Around,
  high: number,
  trim = 0,
  through = 0,
  upright = false,
): Descent | string {
  const [dx, dy] = [x - hand.x, y - hand.y];
  const [turn, far] = [Math.atan2(dy, dx), Math.hypot(dx, dy)];
  if (turn !== between(turn, hand.limits[hand.yaw] ?? [0, 0])) return OUT;
  const { body } = around;
  const floor = -(body.height - x * Math.sin(body.pitch) + y * Math.sin(body.roll));
  // the point between the jaws, so far before the floor
  const at = (f: number, back: number): Point => ({
    r: upright ? far : far - back * Math.sin(f),
    z: floor + through - back * Math.cos(f),
  });
  // the direction in which the hand, over the place, points at it: steeper makes the arc flatter, so there is one
  const off = (f: number) => {
    const top = at(f, (high - through) / -Math.cos(f));
    return arc(hand, top.r, top.z) + trim - f;
  };
  let [flat, steep] = [110 * DEG, 200 * DEG];
  while (steep - flat > 0.2 * DEG) {
    const middle = (flat + steep) / 2;
    if (off(middle) > 0) flat = middle;
    else steep = middle;
  }
  const f = (flat + steep) / 2;
  const long = (high - through) / -Math.cos(f);
  const free = (back: number) => {
    const p = at(f, back);
    const to = postureAt(hand, q, turn, p.r, p.z, f);
    if (!to) return OUT;
    // clear of body and legs by a little more than it must be; the floor is the floor
    const hits = [...touches(hand, to, around, body, KEEPS / 2)].filter(
      ([part, deep]) => part !== AT_FLOOR || deep > KEEPS / 2,
    );
    return hits.sort((a, b) => b[1] - a[1])[0]?.[0] ?? '';
  };
  const first = free(long);
  if (first) return first === AT_FLOOR ? OUT : first;
  // down the line as far as the floor lets the jaws
  let [good, bad] = [long, through / Math.cos(f)];
  while (good - bad > 0.001) {
    const middle = (good + bad) / 2;
    if (free(middle)) bad = middle;
    else good = middle;
  }
  // the jaws must come down to the floor itself, and all of the line must be free
  const low = at(f, good);
  const ends = postureAt(hand, q, turn, low.r, low.z, f);
  if (!ends || lowest(hand, ends, body) > 0.012) return free(bad) === AT_FLOOR ? OUT : free(bad) || OUT;
  for (let k = 1; k < 6; k++) {
    const why = free(mix(good, long, k / 6));
    if (why) return why === AT_FLOOR ? OUT : why;
  }
  return { turn, f, top: at(f, long), low };
}
export const OUT = 'Out of reach';

// ---------------------------------------------------------------- over body and legs
// Seen from its own axis the arm has a ground: over every turn and distance a height from which on it is clear in its arc.
// What bars the hand is all below it, as under a crane. So there is always a way: up, over, and down on the other side.

const CELL: [number, number] = [5 * DEG, 0.012]; // of the ground: turn, and meters from the axis of the arm
const KEEPS = 0.006; // meters from body and legs, more than it must, that a hand goes round them at
const NEARLY = 0.004; // meters between tries for a height
interface Ground {
  body: Body;
  feet: Vec[];
  roll: number;
  heights: Map<number, number>;
  /** of cells whose height nobody needed yet: one at which the arm is not clear */
  barred: Map<number, number>;
  /** the places that were asked for last, and the one for each */
  asked: Map<string, Required<Aim>>;
  /** going aside on the way to `to`: how near the hand was, how high and how far out */
  aside?: { to: Required<Aim>; far: number; r: number; z: number };
}
const grounds = new WeakMap<Hand, Ground>();
/** What is known of the ground, for as long as body and feet stay where they are. */
function groundOf(hand: Hand, q: Angles, around: Around): Ground {
  const roll = (hand.roll && q[hand.roll]) || 0;
  const was = grounds.get(hand);
  const same =
    was &&
    Math.abs(was.roll - roll) < 5 * DEG &&
    Math.abs(was.body.height - around.body.height) < 0.002 &&
    Math.abs(was.body.roll - around.body.roll) + Math.abs(was.body.pitch - around.body.pitch) < DEG &&
    was.feet.every((p, i) => apart(p, around.feet[i] ?? p) < 0.003);
  if (same) return was;
  const now = {
    ...around,
    roll,
    heights: new Map<number, number>(),
    barred: new Map<number, number>(),
    asked: new Map<string, Required<Aim>>(),
  };
  grounds.set(hand, now);
  return now;
}
/** How far the tip gets from the shoulder with the elbow as straight as it may be. */
const reachOf = ([l1, l2, l3]: Hand['parts']) =>
  Math.sqrt(l1 * l1 + l2 * l2 + 2 * l1 * l2 * Math.cos(STRAIGHT)) + l3 - 0.001;
/** What bars the arm with its tip there, in its arc or close to it; empty when nothing does. */
function bars(
  hand: Hand,
  q: Angles,
  { turn = 0, r, z }: Aim,
  trim: number,
  around: Around,
  keeps = 0,
  wide = 16,
): string {
  let why = Math.hypot(r, z - hand.z) > reachOf(hand.parts) ? 'Arm at full reach' : '';
  const f = arc(hand, r, z) + trim;
  for (let n = 0; n <= wide / 4; n++)
    // 0, 8, -8, 16, -16 degrees and so on
    for (const bend of bends(hand, r, z, f + (n % 2 ? 1 : -1) * Math.ceil(n / 2) * 8 * DEG)) {
      const to = { ...q, [hand.yaw]: turn };
      hand.tilts.forEach((n, k) => (to[n] = near(bend[k] ?? 0)));
      if ((to[hand.tilts[1]] ?? 0) * hand.signs[1] < 0) continue; // the elbow under the line
      if (hand.tilts.some((n) => to[n] !== between(to[n] ?? 0, hand.limits[n] ?? [0, 0]))) continue;
      const hits = touches(hand, to, around, around.body, keeps);
      const [worst] = [...hits].filter(([part, deep]) => part !== AT_FLOOR || deep > keeps).sort((a, b) => +(a[0] === AT_FLOOR) - +(b[0] === AT_FLOOR)); // prettier-ignore
      if (!worst) return '';
      why ||= worst[0]; // in the arc itself
      if (worst[0] === AT_FLOOR) return AT_FLOOR; // another direction does not get it deeper
    }
  return why || 'Arm at full reach';
}
/** The height of the ground in one cell; Infinity where the arm is clear at no height. */
function heightAt(hand: Hand, q: Angles, around: Around, i: number, j: number): number {
  const { heights } = groundOf(hand, q, around);
  const key = i * 1000 + j;
  const known = heights.get(key);
  if (known !== undefined) return known;
  const [turn, r] = [i * CELL[0], j * CELL[1]];
  const reach = reachOf(hand.parts);
  const clear = (z: number) => !bars(hand, q, { turn, r, z }, 0, around, KEEPS);
  let low = Infinity;
  const up = Math.sqrt(Math.max(0, reach * reach - r * r));
  const floor = Math.max(-around.body.height, hand.z - up);
  if (up && turn === between(turn, hand.limits[hand.yaw] ?? [0, 0])) {
    let z = hand.z + up - 0.005;
    while (z > floor && !clear(z)) z -= 0.03;
    if (z > floor) {
      let under = z;
      do {
        low = under;
        under -= 0.03;
      } while (under > floor && clear(under));
      while (low - under > NEARLY) {
        const middle = (low + under) / 2;
        if (clear(middle)) low = middle;
        else under = middle;
      }
    }
  }
  heights.set(key, low);
  return low;
}
/** The same between the cells. */
function height(hand: Hand, q: Angles, around: Around, turn: number, r: number): number {
  const [u, v] = [turn / CELL[0], r / CELL[1]];
  const [i, j] = [Math.floor(u), Math.floor(v)];
  return [
    [i, j, 1 - u + i, 1 - v + j],
    [i + 1, j, u - i, 1 - v + j],
    [i, j + 1, 1 - u + i, v - j],
    [i + 1, j + 1, u - i, v - j],
  ].reduce(
    // prettier-ignore
    (sum, [a = 0, b = 0, x = 0, y = 0]) => sum + (x * y > 1e-9 ? x * y * heightAt(hand, q, around, a, b) : 0),
    0,
  );
}
/** The place nearest to the one that is asked for that the arm can have, in its arc. */
function nearest(hand: Hand, q: Angles, to: Required<Aim>, trim: number, around: Around, wide: number): Required<Aim> {
  const ground = groundOf(hand, q, around);
  const text = [to.turn, to.r, to.z, trim].map((v) => v.toFixed(4)).join();
  const known = wide ? ground.asked.get(text) : undefined;
  if (known) return known;
  if (ground.asked.size > 20) ground.asked.clear();
  const keep = (at: Required<Aim>) => {
    ground.asked.set(text, at);
    return at;
  };
  const [low, high] = hand.limits[hand.yaw] ?? [0, 0];
  const floor = -around.body.height;
  const reach = reachOf(hand.parts);
  const k = Math.min(1, reach / Math.max(Math.hypot(to.r, to.z - hand.z), 1e-9));
  const [r, z] = [to.r * k, Math.max(floor, hand.z + (to.z - hand.z) * k)];
  // the same place, too, with the arm turned the other way: over its back, or no longer over it
  const both = [{ turn: to.turn, r, z }, { turn: near(to.turn + Math.PI), r: -r, z }].filter((a) => a.turn === between(a.turn, [low, high])); // prettier-ignore
  const aim = both[0] ?? { turn: between(to.turn, [low, high]), r, z };
  // over its back only in its arc: in another posture it would not get there, or not back
  const bar = (at: Required<Aim>) =>
    bars(hand, q, at, trim, around, wide ? 0 : KEEPS, at.r < 0 ? 16 : Math.max(16, wide));
  const why = bar(aim);
  if (!why) return keep(aim);
  if (both[1] && !bar(both[1])) return keep(both[1]);
  // only the floor is in its way: then it stays over the place that is meant
  if (why === AT_FLOOR)
    for (let z = aim.z; z < aim.z + 0.06; z += 0.002)
      if (!bars(hand, q, { ...aim, z }, trim, around)) return keep({ ...aim, z });
  const [x, y] = [aim.r * Math.cos(aim.turn), aim.r * Math.sin(aim.turn)];
  const cells: { i: number; j: number; off: number }[] = [];
  for (let i = Math.ceil(low / CELL[0]); i <= high / CELL[0]; i++)
    for (let j = to.r < 0 ? -12 : 0; j * CELL[1] <= reach; j++) {
      const [turn, r] = [i * CELL[0], j * CELL[1]];
      cells.push({ i, j, off: Math.hypot(r * Math.cos(turn) - x, r * Math.sin(turn) - y) });
    }
  // where the hand is now is one such place: only what is nearer counts
  const { tip } = chain(hand, q);
  const yaw = q[hand.yaw] ?? 0;
  let best = {
    far: Math.hypot(tip.r * Math.cos(yaw) - x, tip.r * Math.sin(yaw) - y, tip.z - aim.z),
    at: { turn: yaw, r: tip.r, z: tip.z },
  };
  for (const { i, j, off } of cells.sort((a, b) => a.off - b.off)) {
    if (off >= best.far) break;
    const [turn, r] = [i * CELL[0], j * CELL[1]];
    const top = hand.z + Math.sqrt(Math.max(0, reach * reach - r * r)) - 0.005;
    // where it is not clear as high as it may be to be nearer, its height does not matter
    const most = Math.min(top, aim.z + Math.sqrt(Math.max(0, best.far ** 2 - off ** 2)));
    const key = i * 1000 + j;
    if (!ground.heights.has(key)) {
      const barred = ground.barred.get(key);
      if (barred !== undefined && most <= barred) continue;
      if (barred === undefined && bars(hand, q, { turn, r, z: most }, 0, around, KEEPS)) {
        ground.barred.set(key, most);
        continue;
      }
    }
    const z = Math.max(Math.min(aim.z, top), heightAt(hand, q, around, i, j));
    // of two places equally near, the one that needs less of a turn
    const far = Math.hypot(off, z - aim.z) + 0.01 * Math.abs(turn - (q[hand.yaw] ?? 0));
    if (far < best.far) best = { far, at: { turn, r, z } };
  }
  // from the middle of that cell as far toward the place itself as it goes
  let [good, bad] = [0, 1];
  const other = Math.abs(near(aim.turn - best.at.turn)) > Math.PI / 2; // that cell is reached the other way round
  const end = other ? { turn: aim.turn + Math.PI, r: -aim.r, z: aim.z } : aim;
  end.turn = best.at.turn + near(end.turn - best.at.turn);
  const along = (t: number) => ({ turn: mix(best.at.turn, end.turn, t), r: mix(best.at.r, end.r, t), z: mix(best.at.z, end.z, t) }); // prettier-ignore
  while (bad - good > 1 / 32) {
    const middle = (good + bad) / 2;
    if (!bars(hand, q, along(middle), trim, around, KEEPS)) good = middle;
    else bad = middle;
  }
  return keep(along(good));
}
/** How high the hand must be now so that, going there, it comes over everything without having to wait for its height. */
function rise(hand: Hand, q: Angles, to: Required<Aim>, around: Around): number {
  const { tip } = chain(hand, q);
  const yaw = q[hand.yaw] ?? 0;
  const far = Math.abs(to.turn - yaw) * Math.max(Math.abs(tip.r), Math.abs(to.r)) + Math.abs(to.r - tip.r);
  const n = Math.ceil(far / CELL[1]);
  let need = -Infinity;
  for (let k = 1; k < n; k++) {
    const t = k / n;
    const ground = height(hand, q, around, mix(yaw, to.turn, t), mix(tip.r, to.r, t)) - NEARLY;
    // the place itself is clear, and close to it the ground between the cells may say otherwise
    if (ground === Infinity || ground <= mix(tip.z, to.z, t)) continue;
    need = Math.max(need, Math.min(ground, to.z + 2 * far * (1 - t)) - far * t);
  }
  return need;
}

/**
 * The same step as a robot that is led: the base turns, the other joints follow the tip, and the hand points as its arc has
 * it, turned by `trim`. It goes straight where that is clear; over body and legs it rises and comes down again behind them;
 * to a place that the arm cannot have it goes as near as it gets. `why`: what bars it, once it goes no farther.
 */
export function lead(hand: Hand, title: (joint: string) => string, q: Angles, to: Required<Aim>, trim: number, around: Around, dt: number, pace: Pace = { pace: DRAG, swing: SWING }): Required<Next> {
  const { tip, f, f1, f2 } = chain(hand, q);
  const side = sideOf(f2 - f1);
  const yaw = q[hand.yaw] ?? 0;
  const aim = nearest(hand, q, to, trim, around, pace.arc ? 16 : 64);
  const need = rise(hand, q, aim, around);
  const way = toward(hand, q, aim, dt, pace);
  const most = pace.pace * dt;
  // a hand that points far from where its arc has it turns first
  const calm = between(1.5 - Math.abs(near(f - trim - arc(hand, tip.r, tip.z, side))) / (40 * DEG), [0, 1]);
  Object.assign(way, { turn: way.turn * calm, r: way.r * calm, z: way.z * calm });
  const short = need - tip.z;
  if (short > 0) {
    // too low for what is ahead: first up, and on the more the less is missing
    const on = Math.max(0, 1 - short / 0.02);
    Object.assign(way, { turn: way.turn * on, r: way.r * on, z: Math.min(most, short) });
  } else way.z = Math.max(way.z, short);
  let [now, why] = [q, ''];
  if (Math.abs(way.turn) > 1e-5) {
    const turn = between(yaw + way.turn, hand.limits[hand.yaw] ?? [0, 0]);
    const next = { ...q, [hand.yaw]: turn };
    why = worse(hand, next, q, around);
    if (!why) now = next;
  }
  const moves = (a: Angles, b: Angles) => Object.keys(a).some((n) => Math.abs((a[n] ?? 0) - (b[n] ?? 0)) > 1e-5);
  const points = (at: Point) => arc(hand, tip.r + at.r, tip.z + at.z, side) + trim;
  const go = (step: Point, from = now) => slide(hand, title, from, step, points(step), around, dt);
  let next: Next = {};
  if (calm < 1 || Math.hypot(way.r, way.z, way.turn) > 1e-5) {
    next = go(way);
    why = next.why ?? why;
    // barred on its way: the hand goes up or out, which is away from what bars it, or turns into its arc where it is
    const stands = () => !moves(next.q ?? now, q);
    if (stands() && Math.hypot(aim.r - tip.r, (aim.turn - yaw) * tip.r) > 0.004 && further(groundOf(hand, q, around), aim, { turn: yaw, ...tip }))
      for (const aside of [{ r: 0, z: most }, { r: most, z: 0 }]) if (stands()) next = go(aside);
    if (stands()) next = go({ r: 0, z: 0 });
  }
  const end = next.q ?? now;
  if (moves(end, q)) return { q: end, why: '' };
  // the arm could have that place, but not get there from here: from now on it is as if it could not
  if (!pace.arc && apartOf(aim, { turn: yaw, r: tip.r, z: tip.z }) > 0.004) {
    const other = nearest(hand, q, to, trim, around, 0);
    if (apartOf(other, aim) > 0.004) return lead(hand, title, q, to, trim, around, dt, pace);
  }
  // at rest: where the finger is the arm cannot be, and this is why
  if (to.z < tip.z && lowest(hand, q, around.body) < 2 * FLOOR) return { q: end, why: AT_FLOOR };
  if (!why && apartOf(aim, to) > 0.004) why = bars(hand, q, to, trim, around);
  return { q: end, why };
} // prettier-ignore
const apartOf = (a: Required<Aim>, b: Required<Aim>) =>
  Math.hypot(a.r - b.r, a.z - b.z) + Math.abs(a.turn - b.turn) * Math.abs(a.r);
/** Whether going aside is of use: the hand is nearer than any time before, or higher, or farther out. Else it would only go to and fro. */
function further(ground: ReturnType<typeof groundOf>, to: Required<Aim>, { turn, r, z }: Required<Aim>): boolean {
  const far = apartOf(to, { turn, r, z });
  const was = ground.aside && apartOf(ground.aside.to, to) < 0.004 ? ground.aside : undefined;
  if (was && far > was.far - 0.0003 && z < was.z + 0.0003 && r < was.r + 0.0003) return false;
  ground.aside = { to, far: Math.min(far, was?.far ?? far), r: Math.max(r, was?.r ?? r), z: Math.max(z, was?.z ?? z) };
  return true;
}
const AHEAD = 0.06; // meters that a hand that is pushed looks ahead: enough to rise over what comes
/**
 * The same for a hand that is pushed, by joysticks or keys, and not led to a place. `push`: how hard, each -1 to 1, to the
 * left, out and up. Pushed level it keeps its height, `level`: over body and legs it rises, and behind them it is back at it.
 */
export function pushed(hand: Hand, title: (joint: string) => string, q: Angles, push: Required<Aim>, level: number, trim: number, around: Around, dt: number, pace: Pace): Required<Next> {
  const { tip } = chain(hand, q);
  const yaw = q[hand.yaw] ?? 0;
  const own = { arc: true, pace: pace.pace * Math.min(1, Math.hypot(push.r, push.z)), swing: pace.swing * Math.abs(push.turn) };
  const reach = reachOf(hand.parts);
  const at = (far: number): Required<Aim> => {
    const turn = between(yaw + (push.turn * far) / Math.max(Math.abs(tip.r), AHEAD), hand.limits[hand.yaw] ?? [0, 0]);
    const r = Math.max(Math.min(0, tip.r), tip.r + push.r * far); // in, but not over its back
    // as high as it was, or as high as the arm gets there
    const top = hand.z + Math.sqrt(Math.max(0, reach * reach - r * r));
    // to 2 mm: a hand at rest asks for the same place again and again, and that one is known
    const even = (v: number) => Math.round(v * 500) / 500;
    return { turn, r: push.z ? even(r) : r, z: push.z ? even(tip.z + push.z * far) : Math.min(level, top) };
  };
  if (push.r < 0 && !push.turn && !push.z && tip.r < 0.001) return { q, why: 'The hand is all the way in' };
  if (!push.turn && !push.r) return lead(hand, title, q, at(AHEAD), trim, around, dt, own);
  for (const far of [AHEAD, AHEAD / 2, AHEAD / 4]) {
    const to = at(far);
    const ground = height(hand, q, around, to.turn, to.r);
    if (ground === Infinity || to.r > reach) continue;
    if (!push.z && ground - NEARLY > to.z) to.z = ground;
    const next = lead(hand, title, q, to, trim, around, dt, { ...own, pace: own.pace || pace.pace });
    if (!next.why || TOUCH.test(next.why)) return next;
  }
  // at the edge of its reach it goes along that
  const by = { r: push.r * pace.pace * dt, z: push.z * pace.pace * dt };
  const turn = between(yaw + push.turn * pace.swing * dt, hand.limits[hand.yaw] ?? [0, 0]);
  const turned = { ...q, [hand.yaw]: turn };
  const hits = worse(hand, turned, q, around);
  const from = hits ? q : turned;
  const why = hits || (push.turn && turn === yaw ? `${title(hand.yaw)} is at its limit` : '');
  if (!push.r && !push.z) return { q: from, why };
  const next = slide(hand, title, from, by, arc(hand, tip.r + by.r, tip.z + by.z) + trim, around, dt);
  return { q: next.q ?? from, why: next.why ?? why };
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
