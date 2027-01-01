// The robot in three dimensions, without anything that draws: where every shape of robot.urdf is by the angles that the
// robot has measured, how sure that is, and what somebody looks at who turns the model. Meters and radians; the floor is
// at 0, x is ahead of the robot, y to its left, z up.
import type { RobotInfo } from '../contract/http.ts';
import type { State } from '../contract/live.out.ts';
import {
  childOf,
  inward,
  mul,
  outward,
  place,
  type Place,
  rolled,
  type Shape,
  type Vec,
  type Visual,
} from './shape.ts';
import { jointOf, linkOf, servoOf, upper } from './words.ts';

/** `ordered`: nobody has measured it of late, but the servo was told to be there. */
export type Sure = 'measured' | 'ordered' | 'unknown';
/** A resting servo of the arm is read about every 0.6 s, one of a leg more often. */
const PERIOD = 0.6;

export interface Part extends Visual {
  sure: Sure;
}
export interface Model {
  parts: Part[];
  /** where the axes of the body are over the floor, in which the arm is led */
  body: Place;
  /** false: too few legs are known to say where the floor is */
  floor: boolean;
  /** the tilt sensor says how the body leans; else it is drawn level */
  leans: boolean;
  /** joints that are not measured, by name */
  ordered: string[];
  unknown: string[];
}

function sureOf(info: RobotInfo, state: State, joint: string): [Sure, number] {
  const i = info.joints.findIndex((j) => j.name === joint);
  const [is, taken, told] = [state.measured[i], state.taken[i], state.commanded[i]];
  if (typeof is === 'number' && typeof taken === 'number' && state.now - taken <= 3 * PERIOD) return ['measured', is];
  return typeof told === 'number' ? ['ordered', told] : ['unknown', 0];
}
/** Half of the height of a shape as it is turned now. */
function rise({ form, half, mesh, turn: [, , z] }: Visual): number {
  if (mesh) return -mesh.points.reduce((low, p) => Math.min(low, z[0] * p[0] + z[1] * p[1] + z[2] * p[2]), 0);
  if (form === 'sphere') return half[2];
  if (form === 'cylinder') return half[2] * Math.abs(z[2]) + half[0] * Math.hypot(z[0], z[1]);
  return half[0] * Math.abs(z[0]) + half[1] * Math.abs(z[1]) + half[2] * Math.abs(z[2]);
}

/**
 * What hangs on a joint that is only ordered is `ordered` too, and what hangs on one that nobody knows is left out, as
 * nobody can say where it is. Undefined when no joint is known.
 */
export function modelOf(info: RobotInfo, shape: Shape, state: State): Model | undefined {
  const joints = info.joints.map((j) => ({ name: j.name, is: sureOf(info, state, j.name) }));
  const named = (sure: Sure) => joints.filter((j) => j.is[0] === sure).map((j) => j.name);
  const unknown = named('unknown');
  if (unknown.length === joints.length) return undefined;
  const places = place(shape, Object.fromEntries(joints.map((j) => [j.name, j.is[1]])));
  const sure = new Map<string, Sure>([[shape.root, 'measured']]);
  for (const j of shape.joints) {
    const both = [sure.get(j.parent), j.fixed ? 'measured' : joints.find((k) => k.name === j.moves)?.is[0]];
    sure.set(j.child, both.includes('ordered') ? 'ordered' : 'measured');
    if (both.includes('unknown') || both.includes(undefined)) sure.set(j.child, 'unknown');
  }
  // the last links of the legs carry the feet
  const feet = info.legs.filter((leg) => {
    const last = shape.joints.find((j) => j.name === leg.joints.at(-1))?.child ?? '';
    return sure.get(last) !== 'unknown';
  });
  const leaning = rolled([...(state.tilt ?? [0, 0]), 0] as Vec);
  const parts = shape.visuals.flatMap((v): Part[] => {
    const at = places.get(v.link);
    const known = sure.get(v.link) ?? 'unknown';
    if (!at || known === 'unknown') return [];
    const middle = outward({ at: [0, 0, 0], turn: leaning }, outward(at, v.at));
    return [{ ...v, at: middle, turn: mul(leaning, mul(at.turn, v.turn)), sure: known }];
  });
  const low = Math.min(...parts.map((p) => p.at[2] - rise(p)));
  return {
    parts: parts.map((p) => ({ ...p, at: [p.at[0], p.at[1], p.at[2] - low] })),
    body: { at: [0, 0, -low], turn: leaning },
    floor: !info.legs.length || feet.length >= 3,
    leans: state.tilt !== undefined,
    ordered: named('ordered'),
    unknown,
  };
}

/** Less than the smallest step that a servo reports twice: a value that flutters by one step draws nothing. */
const STEP = 0.005;
const about = (m: Model | undefined) => JSON.stringify([m?.floor, m?.leans, m?.ordered, m?.unknown]);
/** Whether these two would look different, or have something else written below them. */
export const looksOther = (a: Model | undefined, b: Model | undefined): boolean =>
  about(a) !== about(b) ||
  a?.parts.length !== b?.parts.length ||
  !!a?.parts.some((p, i) => {
    const q = b?.parts[i];
    if (!q || p.link !== q.link || p.sure !== q.sure) return true;
    const far = Math.hypot(p.at[0] - q.at[0], p.at[1] - q.at[1], p.at[2] - q.at[2]);
    return far > 0.001 || p.turn.some((row, k) => row.some((v, n) => Math.abs(v - (q.turn[k]?.[n] ?? 0)) > STEP));
  });

/**
 * The robot on its way from one report to the next: `part` is 0 at the first and 1 at the second. Everything that is no
 * angle is as the second says at once, and so is an angle that one of the two does not know.
 */
export function between(from: State, to: State, part: number): State {
  const mix = <T extends number | null>(a: readonly T[] | undefined, b: readonly T[]): T[] =>
    b.map((v, i) => {
      const was = a?.[i];
      return typeof was === 'number' && typeof v === 'number' ? ((was + part * (v - was)) as T) : v;
    });
  return {
    ...to,
    measured: mix(from.measured, to.measured),
    commanded: mix(from.commanded, to.commanded),
    ...(to.tilt && { tilt: mix(from.tilt, to.tilt) as [number, number] }),
  };
}

/** What the picture cannot show by itself, a sentence for each. */
export function notes(info: RobotInfo, model: Model): string[] {
  const who = (names: string[]) => (names.length > 3 ? `${names.length} servos` : names.map((n) => servoOf(info, n)).join('; '));
  return [
    ...(model.ordered.length ? [`Striped parts are only ordered to be there, not measured: ${who(model.ordered)}`] : []),
    ...(model.unknown.length ? [`Left out, because the angle isn't known: ${who(model.unknown)}`] : []),
    ...(model.leans ? [] : ["The body is drawn level, because its tilt isn't known"]),
  ];
} // prettier-ignore

// ---------------------------------------------------------------- which part of the robot a shape belongs to

export interface Belongs {
  /** as Home calls it, so that its row lights up */
  part: string;
  title: string;
  to: string;
}
/** By the name of the link; the body itself belongs to nothing that could be opened. */
export function belongings(info: RobotInfo, shape: Shape): Map<string, Belongs> {
  const out = new Map<string, Belongs>();
  for (const j of shape.joints) {
    const joint = jointOf(info, j.moves);
    const above = out.get(j.parent);
    if (j.fixed && above) out.set(j.child, above);
    if (j.fixed || !joint) continue;
    const leg = info.legs.find((l) => l.joints.includes(joint.name));
    const part = leg ? `leg-${leg.name}` : joint.direct ? 'limb' : 'legs';
    out.set(j.child, { part, title: upper(servoOf(info, joint.name)), to: linkOf(info, joint.name) });
  }
  // a sensor is drawn where its frame is, or by the link that carries the frame
  const drawn = (link: string) => shape.visuals.some((v) => v.link === link);
  for (const [kind, part] of [['color', 'camera'], ['scan', 'lidar']] as const) {
    const sensor = info.sensors.find((s) => s.kinds.includes(kind));
    let link = sensor?.frame;
    while (link !== undefined && !drawn(link)) link = shape.joints.find((j) => j.child === link && j.fixed)?.parent;
    if (sensor && link !== undefined && link !== shape.root)
      out.set(link, { part, title: sensor.title, to: `/${part}` });
  } // prettier-ignore
  return out;
}

/** A servo belongs to the joint that it turns, though it is screwed to the link before. */
export const belongsTo = (own: Map<string, Belongs>, shape: Shape, { servo, link }: Visual): Belongs | undefined =>
  own.get(servo === undefined ? link : childOf(shape, servo));

// ---------------------------------------------------------------- the eye

/** From where somebody looks. `around`: 0 from ahead of the robot, a quarter turn from its left. */
export interface Eye {
  around: number;
  above: number;
  far: number;
  to: Vec;
}
/** Half of the angle that the picture spans from its lower to its upper edge. */
export const HALF_VIEW = 0.3;
const FIRST = { around: 0.6, above: 0.42 };
/** The whole robot in the middle, from ahead and a little to its left, turning about its own middle. */
export function firstEye(model: Model, wide: number): Eye {
  const corners = model.parts.flatMap((p) =>
    [0, 1, 2, 3, 4, 5, 6, 7].map((n) => outward(p, p.half.map((h, i) => (n & (1 << i) ? h : -h)) as Vec)),
  );
  let eye: Eye = { ...FIRST, far: 10, to: [0, 0, 0] };
  // what is near looks larger, so the right distance and height are found step by step
  for (let step = 0; step < 6; step++) {
    const seen = corners.map((c) => seenAt(eye, wide, c) ?? ([0, 0] as const));
    const ups = seen.map(([, y]) => y);
    const [low, high] = [Math.min(...ups), Math.max(...ups)];
    const reach = Math.max((high - low) / 2, ...seen.map(([x]) => Math.abs(x)));
    const up = (((low + high) / 2) * eye.far * Math.tan(HALF_VIEW)) / Math.cos(eye.above);
    eye = { ...eye, far: Math.max(0.05, (eye.far * reach) / 0.85), to: [0, 0, eye.to[2] + up] };
  }
  return eye;
}
export const turned = (eye: Eye, around: number, above: number): Eye => ({
  ...eye,
  around: eye.around + around,
  above: Math.max(0, Math.min(1.55, eye.above + above)),
});
/** `times` nearer. `first` has the distance that shows all of the robot. */
export const nearer = (eye: Eye, times: number, first: Eye): Eye => ({
  ...eye,
  far: Math.max(first.far / 2.5, Math.min(first.far * 2, eye.far / times)),
});
/** Where the eye is, with its axes in the columns of `turn`: to the right, up, and back to the eye. */
export function eyePlace({ around, above, far, to }: Eye): Place {
  const [c, s, cu, su] = [Math.cos(around), Math.sin(around), Math.cos(above), Math.sin(above)];
  const turn: Place['turn'] = [
    [-s, -su * c, cu * c],
    [c, -su * s, cu * s],
    [0, cu, su],
  ];
  return { at: outward({ at: to, turn }, [0, 0, far]), turn };
}
/** Where a point is in the picture: from -1 at the left or lower edge to 1. `wide`: width by height of the picture. */
export function seenAt(eye: Eye, wide: number, point: Vec): [number, number] | undefined {
  const [x, y, z] = inward(eyePlace(eye), point);
  const k = -z * Math.tan(HALF_VIEW);
  return z < 0 ? [x / (k * wide), y / k] : undefined;
}
/** How far along `way` it meets the outside of a triangle. */
function meets(from: Vec, way: Vec, a: Vec, b: Vec, c: Vec): number {
  const less = (p: Vec, q: Vec): Vec => [p[0] - q[0], p[1] - q[1], p[2] - q[2]];
  const cross = (p: Vec, q: Vec): Vec => [p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]];
  const dot = (p: Vec, q: Vec) => p[0] * q[0] + p[1] * q[1] + p[2] * q[2];
  const [ab, ac, to] = [less(b, a), less(c, a), less(from, a)];
  const out = cross(ab, ac);
  const down = -dot(way, out);
  if (down <= 0) return Infinity;
  const aside = cross(to, way);
  const [u, v] = [dot(ac, aside) / down, -dot(ab, aside) / down];
  return u >= 0 && v >= 0 && u + v <= 1 ? dot(to, out) / down : Infinity;
} // prettier-ignore
type Spot = readonly [number, number];
/** From the eye through this place of the picture. */
function ray(eye: Eye, wide: number, [x, y]: Spot): { from: Vec; way: Vec } {
  const { at, turn } = eyePlace(eye);
  const k = Math.tan(HALF_VIEW);
  return { from: at, way: outward({ at: [0, 0, 0], turn }, [x * k * wide, y * k, -1]) };
}
/**
 * The point that a pointer at this place of the picture means when it drags something that is at `near`. Seen from the
 * side it moves in the upright plane that faces the eye, so up is up and nothing else; seen from above, level.
 */
export function dragged(eye: Eye, wide: number, spot: Spot, near: Vec): Vec | undefined {
  const { from, way } = ray(eye, wide, spot);
  const level = eye.above > Math.PI / 4;
  const face: Vec = level ? [0, 0, 1] : [Math.cos(eye.around), Math.sin(eye.around), 0];
  const along = (v: Vec) => face[0] * v[0] + face[1] * v[1] + face[2] * v[2];
  const far = (along(near) - along(from)) / along(way);
  return far > 0 ? [from[0] + far * way[0], from[1] + far * way[1], from[2] + far * way[2]] : undefined;
}
/** How much of a part is seen: 0 when others hide it, 1 when nothing is before it. */
export function inSight(model: Model, eye: Eye, wide: number, part: Part): number {
  const ends = [0, 1, 2, 3, 4, 5, 6, 7].flatMap((n) => {
    const at = seenAt(eye, wide, outward(part, part.half.map((h, i) => (n & (1 << i) ? h : -h)) as Vec));
    return at ? [at] : [];
  });
  const span = (k: 0 | 1) => [Math.min(...ends.map((p) => p[k])), Math.max(...ends.map((p) => p[k]))] as const;
  const [[left, right], [low, high]] = [span(0), span(1)];
  let [all, seen] = [0, 0];
  for (let i = 0.5; i < 6; i++)
    for (let j = 0.5; j < 6; j++) {
      const spot = [left + ((right - left) * i) / 6, low + ((high - low) * j) / 6] as const;
      if (!partAt({ ...model, parts: [part] }, eye, wide, spot)) continue;
      all += 1;
      if (partAt(model, eye, wide, spot) === part) seen += 1;
    }
  return all ? seen / all : 0;
}
/** The part that is seen at this place of the picture. */
export function partAt(model: Model, eye: Eye, wide: number, spot: Spot): Part | undefined {
  const { from, way } = ray(eye, wide, spot);
  let found: { part: Part; far: number } | undefined;
  for (const part of model.parts) {
    const { half, mesh, ...at } = part;
    const a = inward(at, from);
    const d = inward({ at: [0, 0, 0], turn: at.turn }, way);
    // between the two planes of each pair at once is within the box
    const pairs = ([0, 1, 2] as const).map((n) => [(-half[n] - a[n]) / d[n], (half[n] - a[n]) / d[n]].sort((p, q) => p - q));
    const [into, out] = [Math.max(...pairs.map((p) => p[0] ?? 0)), Math.min(...pairs.map((p) => p[1] ?? 0))];
    if (into > out || into <= 0 || into >= (found?.far ?? Infinity)) continue;
    let far = into;
    if (mesh) {
      far = Infinity;
      for (const face of mesh.faces) {
        const [p, q, r] = face.map((n) => mesh.points[n]);
        if (p && q && r) far = Math.min(far, meets(a, d, p, q, r));
      }
    }
    if (far < (found?.far ?? Infinity)) found = { part, far };
  }
  return found?.part;
} // prettier-ignore
