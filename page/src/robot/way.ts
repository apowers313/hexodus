// Where a walk leads: numbers only, no drawing and no words. As if no foot slips: on carpet a walk without a
// distance gets less far, and the first seconds of a fast walk are a little shorter, because it starts gently.
import type { RobotInfo } from '../contract/http.ts';
import type { State } from '../contract/live.out.ts';

/** Speeds ahead and left in m/s and of turning left in rad/s, and for how many seconds. */
export type Way = readonly [ahead: number, left: number, turn: number, seconds: number];
/** A place on the floor, seen from where the robot is now: meters ahead and left, radians turned left. */
export type Place = readonly [ahead: number, left: number, turned: number];

/** A walk without an end is shown for this long. */
export const LOOK = 3;

/** The speed that the robot will accept: slower in the same direction, where all parts together are too much. */
export function limited(velocity: readonly number[], max: RobotInfo['max_speed']): [number, number, number] {
  const part = ([0, 1, 2] as const).map((k) => (velocity[k] ? velocity[k] / (max?.[k] ?? 0) : 0));
  const over = Math.max(1, Math.hypot(...part));
  return ([0, 1, 2] as const).map((k) => (velocity[k] ?? 0) / over) as [number, number, number];
}

/** Where the robot is after so many seconds at this speed: on a circle, when it turns as it walks. */
export function placeAfter([ahead, left, turn]: readonly number[], seconds: number): Place {
  const a = (turn ?? 0) * seconds;
  const [along, aside] = Math.abs(a) < 1e-6 ? [1, 0] : [Math.sin(a) / a, (1 - Math.cos(a)) / a];
  const [x, y] = [(ahead ?? 0) * seconds, (left ?? 0) * seconds];
  return [x * along - y * aside, x * aside + y * along, a];
}
/** The way in equal parts, from here to its end. */
export const placesOf = (way: Way, parts = 24): Place[] =>
  Array.from({ length: parts + 1 }, (_, i) => placeAfter(way, (way[3] * i) / parts));

/** The speed at which the robot walks now, as the gait does it. Undefined: it does not walk. */
export function speedNow(state: State | undefined): readonly number[] | undefined {
  const velocity = state?.status === 'moving' ? (state.walking?.velocity ?? state.wish?.velocity) : undefined;
  return velocity?.some(Boolean) ? velocity : undefined;
}
/** Where the robot goes when somebody else walks it; as far as that walk still is, where it has an end. */
export function wayOfOther(state: State | undefined): Way | undefined {
  const velocity = speedNow(state);
  if (!velocity) return undefined;
  const [ahead = 0, left = 0, turn = 0] = velocity;
  const until = state?.wish?.until;
  const rate = until?.unit === 'meters' ? Math.hypot(ahead, left) : until?.unit === 'radians' ? Math.abs(turn) : 0;
  const gone = state?.walked && state.walked.number === until?.number ? state.walked.gone : 0;
  const rest = until && rate ? Math.max(0, until.amount - gone) / rate : LOOK;
  return [ahead, left, turn, Math.min(LOOK, rest)];
}
