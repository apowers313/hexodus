// The numbers of a calibration, from the positions the robot reports while its owner turns the joints by hand.
import type { Calibration, JointInfo, RobotInfo } from '../contract/http.ts';
import type { State } from '../contract/live.out.ts';

/** Both ends of a joint were reached when it has moved over this share of its range. */
const ENOUGH = 0.6;

/** Smallest and largest angle of each joint so far, without the zero point that is in force. */
export type Spans = Record<string, [number, number]>;

export const raw = (info: RobotInfo, state: State): Record<string, number> =>
  Object.fromEntries(
    info.joints.flatMap((j, i) =>
      typeof state.measured[i] === 'number' ? [[j.name, state.measured[i] + j.zero]] : [],
    ),
  );

export function widen(spans: Spans, now: Record<string, number>): Spans {
  let next = spans;
  for (const [name, at] of Object.entries(now)) {
    const old = spans[name];
    if (old && at >= old[0] && at <= old[1]) continue;
    if (next === spans) next = { ...spans };
    next[name] = old ? [Math.min(old[0], at), Math.max(old[1], at)] : [at, at];
  }
  return next;
}
export function isMeasured(joint: JointInfo, spans: Spans): boolean {
  const span = spans[joint.name];
  return span !== undefined && span[1] - span[0] >= ENOUGH * (joint.limits[1] - joint.limits[0]);
}
/** What is sent when the robot stands in the drawn pose: there every angle is zero. */
export function jointsOf(spans: Spans, zero: Record<string, number>): NonNullable<Calibration['joints']> {
  return Object.fromEntries(
    Object.entries(spans).flatMap(([name, [low, high]]) => {
      const at = zero[name];
      return at === undefined ? [] : [[name, { range: [low - at, high - at], zero: at }]];
    }),
  );
}
/** The mean of what the tilt sensor sent while the robot lay still on level ground. */
export function tiltOf(samples: State['imu']): Calibration['tilt'] {
  const mean = (k: number) => samples.reduce((sum, s) => sum + (s[k] ?? 0), 0) / Math.max(1, samples.length);
  return { turn: [mean(1), mean(2), mean(3)], acceleration: [mean(4), mean(5), mean(6)] };
}
