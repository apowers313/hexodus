// Where the parts of the robot are in its two drawings, from above and from the side, in meters: right and down.
// Everything comes from robot.urdf, so another robot is drawn as true as this one.
import type { RobotInfo } from '../contract/http.ts';
import { childOf, outward, place, type Place, type Shape, type Vec } from './shape.ts';

export type Dot = readonly [right: number, down: number];
/** The place of a joint's axis, which is where its servo sits. */
export interface Spot {
  joint: string;
  at: Dot;
}
export interface LegAbove {
  slot: string;
  title: string;
  spots: Spot[];
  foot: Dot;
}
const seen = ({ at }: Place): Dot => [-at[1], -at[0]];

/**
 * From above every leg joint stands at 0, where its servo is in the middle of its travel. That is the pose of the
 * drawings of the specification, and near that of the standing robot. Measured angles would hide servos: on a robot
 * that lies down the knees come up beside the hips. The arm is in the pose it is carried in.
 */
export function fromAbove(info: RobotInfo, shape: Shape) {
  const places = place(shape, Object.values(info.poses)[0] ?? {});
  const at = (link: string | undefined) => {
    const found = places.get(link ?? '');
    return found && seen(found);
  };
  const spotsOf = (joints: string[]): Spot[] =>
    joints.flatMap((joint) => {
      const found = at(childOf(shape, joint));
      return found ? [{ joint, at: found }] : [];
    });
  const front = Math.max(...info.legs.map((l) => Math.abs(l.hip_at[0])), 0.001);
  const legs = info.legs.flatMap((leg): LegAbove[] => {
    const [ahead, left] = leg.hip_at;
    const row = ahead > front / 3 ? 'front' : ahead < -front / 3 ? 'rear' : 'middle';
    const spots = spotsOf(leg.joints);
    const end = childOf(shape, leg.joints.at(-1) ?? '');
    const foot = at(shape.joints.find((j) => j.parent === end)?.child) ?? spots.at(-1)?.at;
    return foot ? [{ slot: `${left > 0 ? 'left' : 'right'}-${row}`, title: leg.title, spots, foot }] : [];
  });
  const arm = armOf(info);
  const sensor = (kind: string) => at(info.sensors.find((s) => s.kinds.includes(kind))?.frame);
  return {
    legs,
    arm: spotsOf(arm),
    tip: at(tipOf(info, shape, arm)),
    camera: sensor('color'),
    scanner: sensor('scan'),
  };
}
const armOf = (info: RobotInfo) => info.joints.filter((j) => j.direct).map((j) => j.name);

/** Links that hang on this joint, with how far they are from it when all of them are stretched out. */
function beyond(shape: Shape, joint: string): Map<string, number> {
  const from = childOf(shape, joint);
  const far = new Map([[from, 0]]);
  for (const j of shape.joints) {
    const before = far.get(j.parent);
    if (before !== undefined) far.set(j.child, before + Math.hypot(...j.at));
  }
  return far;
}
/** The end of the hand: the link farthest from the last joint that is not the gripper. */
function tipOf(info: RobotInfo, shape: Shape, arm: string[]): string | undefined {
  const last = arm.filter((name) => !info.joints.find((j) => j.name === name)?.opening).at(-1);
  return last && [...beyond(shape, last)].sort((a, b) => b[1] - a[1])[0]?.[0];
}

/** Which way the arm reaches, from above: at right angles to the axis of its first joint that tilts. */
function headingOf(shape: Shape, joints: string[], places: Map<string, Place>): number {
  for (const name of joints) {
    const joint = shape.joints.find((j) => j.name === name);
    const found = joint && places.get(joint.child);
    if (!found) continue;
    const [x, y, z] = outward({ at: [0, 0, 0], turn: found.turn }, joint.axis);
    if (Math.abs(z) < 0.7) return Math.atan2(x, -y);
  }
  return 0;
}
/**
 * The arm with these angles, seen at right angles to where it reaches. So its servos stay apart when its base turns:
 * the robot below it turns in the picture instead. `box`: x, y, width and height that every pose fits into.
 */
export function armSide(info: RobotInfo, shape: Shape, angles: Record<string, number>) {
  const joints = armOf(info);
  const rest = place(shape, {});
  const places = place(shape, angles);
  // an arm whose axis points the other way is not drawn backward
  const back = Math.cos(headingOf(shape, joints, rest)) < 0 ? Math.PI : 0;
  const turned = headingOf(shape, joints, places) + back;
  const heading = Math.atan2(Math.sin(turned), Math.cos(turned));
  const flat = ([x, y, z]: Vec): Dot => [x * Math.cos(heading) + y * Math.sin(heading), -z];
  const spots = joints.flatMap((joint): Spot[] => {
    const found = places.get(childOf(shape, joint));
    return found ? [{ joint, at: flat(found.at) }] : [];
  });
  const end = places.get(tipOf(info, shape, joints) ?? '');

  // how far the arm can reach from its first joint, all stretched out
  const first = rest.get(childOf(shape, joints[0] ?? ''))?.at ?? [0, 0, 0];
  const reach = Math.max(...beyond(shape, joints[0] ?? '').values());
  const deck = info.outline.map(([x]) => x);
  const left = Math.min(...deck, first[0] - reach);
  const right = Math.max(...deck, first[0] + reach);
  const top = first[2] + reach;
  const height = top + (info.pose_limits.height?.[1] ?? 0.05) + 0.03;
  const width = Math.max(right - left, height * WIDE);
  const box = [(left + right - width) / 2, -top - 0.01, width, width / WIDE] as const;
  return { places, spots, tip: end && flat(end.at), heading, flat, box };
}
/** Width of the drawing from the side for one of height; .limbpic has the same. */
export const WIDE = 5 / 4;
