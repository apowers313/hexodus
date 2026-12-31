// Where the arm is: its angles, the stored positions, and what the camera on it sees of the floor.
import type { RobotInfo } from '../contract/http.ts';
import type { State } from '../contract/live.out.ts';
import { place, type Shape, inward } from './shape.ts';
import { readable } from './words.ts';

const DEG = Math.PI / 180;

/** Angle a joint has or was sent to. */
export const angle = (info: RobotInfo, state: State | undefined, name: string): number | undefined => {
  const i = info.joints.findIndex((j) => j.name === name);
  return state?.commanded[i] ?? state?.measured[i] ?? undefined;
};
export const measured = (info: RobotInfo, state: State | undefined) =>
  Object.fromEntries(
    info.joints.flatMap((j, i) => (typeof state?.measured[i] === 'number' ? [[j.name, state.measured[i]]] : [])),
  );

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

/** How far below the middle of the camera's picture the floor lies that is 1 m ahead; undefined when it is not in view. */
export function floorInView(info: RobotInfo, shape: Shape, angles: Record<string, number>): number | undefined {
  const camera = info.sensors.find((s) => s.kinds.includes('color'));
  const places = place(shape, angles);
  const eye = camera && places.get(camera.frame);
  const floor = Math.min(...[...places.values()].map((p) => p.at[2]));
  if (!eye) return undefined;
  const [x, y, z] = inward(eye, [1, 0, floor]);
  // ponytail: half of 0.7 is a usual height of a picture; the lens itself is known only once a picture has arrived
  return z > 0.1 && Math.abs(x / z) < 0.4 && Math.abs(y / z) < 0.35 ? y / z : undefined;
}
/** The pose for driving: Look ahead where the robot has it, else the one that shows the floor ahead best. */
export function lookDown(info: RobotInfo, shape: Shape, angles: Record<string, number>): string | undefined {
  const seen = Object.keys(info.poses).flatMap((pose) => {
    const at = floorInView(info, shape, { ...angles, ...info.poses[pose] });
    return at === undefined ? [] : [{ pose, off: Math.abs(at) }];
  });
  return (seen.find((s) => s.pose === 'look_ahead') ?? seen.sort((a, b) => a.off - b.off)[0])?.pose;
}
