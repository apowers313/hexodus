// What each motion control asks the robot for while it is pressed. All sizes come from the robot's description.
import type { RobotInfo } from '../contract/http.ts';
import type { State } from '../contract/live.out.ts';
import type { Motion, Path } from './live.ts';
import { place, type Shape, inward } from './shape.ts';
import { readable } from './words.ts';

export type Walk = 'forward' | 'back' | 'left' | 'right' | 'turn-left' | 'turn-right';
export type Speed = 'Slow' | 'Normal' | 'Fast';
export type BodyPart = 'height' | 'roll' | 'pitch';

const PATHS: Record<Walk, Path> = {
  forward: [1, 0, 0], back: [-0.7, 0, 0], left: [0, 0.6, 0], right: [0, -0.6, 0], 'turn-left': [0, 0, 1.3], 'turn-right': [0, 0, -1.3],
}; // prettier-ignore
const DOING: Record<Walk, string> = {
  forward: 'Walking forward', back: 'Walking backward', left: 'Stepping left', right: 'Stepping right',
  'turn-left': 'Turning left', 'turn-right': 'Turning right',
}; // prettier-ignore
const SHARE: Record<Speed, number> = { Slow: 0.5, Normal: 0.75, Fast: 1 };
const FULL: Path = [1, 0.6, 1.3];
const STEP_MS = 1000;
const WAIT = 150; // a press shorter than this moves no joint
const DEG = Math.PI / 180;
const JOINT_RATE = 10 * DEG;
const POSE_RATE = 60 * DEG;
const POSE_STEP = 25 * DEG;
const BODY_RATE = { height: 0.015, roll: 6 * DEG, pitch: 6 * DEG }; // meters and radians a second
const BODY_STEP = { height: 0.005, roll: 2 * DEG, pitch: 2 * DEG };

const between = (v: number, [a, b]: readonly [number, number]) => Math.max(a, Math.min(b, v));

function velocity(info: RobotInfo, path: Path, share: number): Path {
  const top = info.max_speed ?? [0, 0, 0];
  const of = (k: 0 | 1 | 2) => between((path[k] / FULL[k]) * share, [-1, 1]) * top[k];
  return [of(0), of(1), of(2)];
}
export function walk(info: RobotInfo, way: Walk, speed: Speed, steps?: number): Motion {
  const path = PATHS[way];
  const run = steps ? { steps, ms: STEP_MS } : undefined;
  const wish = {
    velocity: (info.max_speed ?? [0, 0, 0]).map(
      (top, k) => Math.sign(path[k] ?? 0) * top * SHARE[steps ? 'Slow' : speed],
    ) as Path,
  };
  return { kind: way, doing: DOING[way], path, run, next: () => wish };
}
/** Walking on a curve that the mouse draws; the path comes with every wish. */
export function steer(info: RobotInfo, speed: Speed, path: Path): Motion {
  return {
    kind: 'steer',
    doing: DOING.forward,
    path,
    next: (_, now = path) => ({ velocity: velocity(info, now, SHARE[speed]) }),
  };
}

/** Angle a joint has or was sent to. */
export const angle = (info: RobotInfo, state: State | undefined, name: string): number | undefined => {
  const i = info.joints.findIndex((j) => j.name === name);
  return state?.commanded[i] ?? state?.measured[i] ?? undefined;
};
export const measured = (info: RobotInfo, state: State | undefined) =>
  Object.fromEntries(
    info.joints.flatMap((j, i) => (typeof state?.measured[i] === 'number' ? [[j.name, state.measured[i]]] : [])),
  );

/**
 * Leads joints from where they are to their targets at one rate, all arriving together. It ends when they are there,
 * or a while after they should have been.
 */
function lead(
  kind: string,
  doing: string,
  from: Record<string, number>,
  to: Record<string, number>,
  rate: number,
  once: boolean,
  now: () => State | undefined,
  info: RobotInfo,
): Motion {
  // prettier-ignore
  const names = Object.keys(to);
  const far = Math.max(1e-6, ...names.map((n) => Math.abs((to[n] ?? 0) - (from[n] ?? 0))));
  const wait = once ? 0 : WAIT;
  const needs = (far / rate) * 1000;
  return {
    kind,
    doing,
    run: once ? { steps: 1, ms: needs + 2000 } : undefined,
    next: (ms) => {
      const part = Math.min(1, Math.max(0, ms - wait) / needs);
      const joints = Object.fromEntries(names.map((n) => [n, (from[n] ?? 0) + ((to[n] ?? 0) - (from[n] ?? 0)) * part]));
      const there = names.every((n) => Math.abs((angle(info, now(), n) ?? 0) - (to[n] ?? 0)) < 0.004);
      return part === 1 && (there || ms > wait + needs + 1500) ? null : { joints };
    },
  };
}
type Now = () => State | undefined;

export function toPose(info: RobotInfo, pose: string, once: boolean, now: Now): Motion | undefined {
  const end = info.poses[pose] ?? {};
  const from: Record<string, number> = {};
  for (const name of Object.keys(end)) {
    const at = angle(info, now(), name);
    if (at === undefined) return undefined;
    from[name] = at;
  }
  const far = Math.max(1e-6, ...Object.keys(end).map((n) => Math.abs((end[n] ?? 0) - (from[n] ?? 0))));
  const part = once ? Math.min(1, POSE_STEP / far) : 1;
  const to = Object.fromEntries(
    Object.keys(end).map((n) => [n, (from[n] ?? 0) + ((end[n] ?? 0) - (from[n] ?? 0)) * part]),
  );
  return lead(`pose:${pose}`, 'Moving the arm', from, to, POSE_RATE, once, now, info);
}
/** One joint toward its larger (1) or smaller (-1) angle, or the gripper toward open (1) or closed (-1). */
export function turnJoint(info: RobotInfo, name: string, way: 1 | -1, once: boolean, now: Now): Motion | undefined {
  const joint = info.joints.find((j) => j.name === name);
  const from = angle(info, now(), name);
  if (!joint || from === undefined) return undefined;
  const { opening } = joint;
  const grip = opening ? Math.abs(opening[1] - opening[0]) : 0;
  const end = opening ? opening[way > 0 ? 1 : 0] : joint.limits[way > 0 ? 1 : 0];
  const step = opening ? grip * 0.1 : 2 * DEG;
  const to = once ? from + between(end - from, [-step, step]) : end;
  return lead(
    `joint:${name}:${way}`,
    'Moving the arm',
    { [name]: from },
    { [name]: to },
    opening ? grip * 0.3 : JOINT_RATE,
    once,
    now,
    info,
  );
}
export const atLimit = (info: RobotInfo, name: string, way: 1 | -1, at: number | undefined) => {
  const joint = info.joints.find((j) => j.name === name);
  if (!joint || at === undefined) return false;
  const [low, high] = joint.opening ?? joint.limits;
  const end = way > 0 ? high : low;
  return high > low === way > 0 ? at >= end - 0.009 : at <= end + 0.009;
};

/** Height and tilt of the body: the numbers the page asked for last, since the robot does not report a height. */
export type BodyPose = Record<BodyPart, number>;
export function moveBody(
  info: RobotInfo,
  from: BodyPose,
  part: BodyPart,
  way: 1 | -1,
  once: boolean,
  tell: (pose: BodyPose) => void,
): Motion {
  // prettier-ignore
  const limits = info.pose_limits[part] ?? [from[part], from[part]];
  let last = 0;
  return {
    kind: `body:${part}:${way}`,
    doing: 'Moving the body',
    run: once ? { steps: 1, ms: 1500 } : undefined,
    next: (ms) => {
      const moved = once ? BODY_STEP[part] : (BODY_RATE[part] * Math.max(0, ms - WAIT)) / 1000;
      const to = between(from[part] + way * moved, limits);
      const pose: BodyPose = { ...from, [part]: to };
      tell({ ...from, [part]: to });
      // at the limit it holds for a moment, so that the robot gets there
      if (to !== limits[way > 0 ? 1 : 0]) last = ms;
      return ms - last > 800 ? null : { pose: known(info, pose) };
    },
  };
}
export function level(info: RobotInfo, from: BodyPose, tell: (pose: BodyPose) => void): Motion {
  const to = { ...from, roll: 0, pitch: 0 };
  const needs = (Math.max(Math.abs(from.roll), Math.abs(from.pitch), 1e-6) / BODY_RATE.roll) * 1000;
  return {
    kind: 'body:level',
    doing: 'Moving the body',
    next: (ms) => {
      const part = Math.min(1, Math.max(0, ms - WAIT) / needs);
      const pose = { height: from.height, roll: from.roll * (1 - part), pitch: from.pitch * (1 - part) };
      tell(part === 1 ? to : pose);
      return ms > WAIT + needs + 800 ? null : { pose: known(info, pose) };
    },
  };
}
const known = (info: RobotInfo, pose: BodyPose) =>
  Object.fromEntries(Object.entries(pose).filter(([part]) => info.pose_limits[part as BodyPart]));

// ---------------------------------------------------------------- named poses of the arm

export const poseTitle = (info: RobotInfo, pose: string) => info.pose_titles[pose] ?? readable(pose);
/** Name of the pose the arm is in, if it is in one. */
export function poseNow(info: RobotInfo, state: State | undefined): string | undefined {
  return Object.keys(info.poses).find((pose) =>
    Object.entries(info.poses[pose] ?? {}).every(
      ([name, at]) => Math.abs((angle(info, state, name) ?? 99) - at) < 3 * DEG,
    ),
  );
}
export function limbWords(info: RobotInfo, state: State): string {
  if (state.gripped) return 'Holding something';
  const pose = poseNow(info, state);
  return pose ? poseTitle(info, pose) : 'Between poses';
}

/** How far below the middle of the camera's picture the floor lies that is 0.6 m ahead; undefined when it is not in view. */
export function floorInView(info: RobotInfo, shape: Shape, angles: Record<string, number>): number | undefined {
  const camera = info.sensors.find((s) => s.kinds.includes('color'));
  const places = place(shape, angles);
  const eye = camera && places.get(camera.frame);
  const floor = Math.min(...[...places.values()].map((p) => p.at[2]));
  if (!eye) return undefined;
  const [x, y, z] = inward(eye, [0.6, 0, floor]);
  // ponytail: half of 0.7 is a usual height of a picture; the lens itself is known only once a picture has arrived
  return z > 0.1 && Math.abs(x / z) < 0.4 && Math.abs(y / z) < 0.35 ? y / z : undefined;
}
/** The pose that shows the floor ahead best: the one for driving. */
export function lookDown(info: RobotInfo, shape: Shape, angles: Record<string, number>): string | undefined {
  const seen = Object.keys(info.poses).flatMap((pose) => {
    const at = floorInView(info, shape, { ...angles, ...info.poses[pose] });
    return at === undefined ? [] : [{ pose, off: Math.abs(at) }];
  });
  return seen.sort((a, b) => a.off - b.off)[0]?.pose;
}
