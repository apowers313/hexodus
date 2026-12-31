// The model stands as the robot does. Feet: the same numbers that hold the safety program and Python to each other.
// Hand: the formulas with which the page leads the arm.
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { FakeRobot } from '../fake/robot.ts';
import type { State } from '../src/contract/live.out.ts';
import { chain, handOf } from '../src/robot/hand.ts';
import { belongings, firstEye, linkAt, looksOther, type Model, modelOf, nearer, notes, type Part, seenAt, turned } from '../src/robot/model.ts'; // prettier-ignore
import { outward, readUrdf, type Vec } from '../src/robot/shape.ts';
import { ROSPIDER, SMALL } from './line.ts';

const robot = new FakeRobot(ROSPIDER);
const { info } = robot;
const shape = readUrdf(robot.urdf);
const lying = robot.state();
robot.standNow();
robot.poseNow('carry');
const standing = robot.state();

const model = (state: State): Model => {
  const made = modelOf(info, shape, state);
  if (!made) throw new Error('no model');
  return made;
};
/** The state with these joints measured there, on a level body. */
const at = (angles: Record<string, number>, state = standing): State => ({
  ...state,
  tilt: [0, 0],
  measured: info.joints.map((j, i) => angles[j.name] ?? state.measured[i] ?? null),
});
const change = (what: 'measured' | 'commanded' | 'taken', joint: string, to: number | null, state = standing): State => ({
  ...state, [what]: info.joints.map((j, i) => (j.name === joint ? to : (state[what][i] ?? null))),
}); // prettier-ignore
const part = (m: Model, link: string): Part => {
  const found = m.parts.find((p) => p.link === link);
  if (!found) throw new Error(`${link} is not drawn`);
  return found;
};
/** A point from the middle of the body, as the rest of the project counts; the model counts from the floor. */
const fromBody = (m: Model, [x, y, z]: Vec): Vec => [x, y, z - (part(m, 'base_link').at[2] - 0.008)];
const footOf = (m: Model, leg: string) => outward(part(m, `${leg}_foot`), [0.006, 0, 0]);

describe('the model', () => {
  const { legs } = JSON.parse(readFileSync('../tests/both_sides.json', 'utf8')) as {
    legs: { leg: string; angles: number[] | null; foot: Vec }[];
  };
  it.each(legs.filter((l) => l.angles))(
    'has the foot of $leg at $angles where the robot has it',
    ({ leg, angles, foot }) => {
      const joints = info.legs.find((l) => l.name === leg)?.joints ?? [];
      const m = model(at(Object.fromEntries(joints.map((j, i) => [j, angles?.[i] ?? 0]))));
      fromBody(m, footOf(m, leg)).forEach((v, k) => expect(v).toBeCloseTo(foot[k] ?? NaN, 5));
    },
  );
  it.each(Object.keys(info.poses))('has the hand where the arm is led to: %s', (pose) => {
    const hand = handOf(info, shape);
    if (!hand) throw new Error();
    const angles = { ...info.poses[pose], limb_yaw: 0.4 };
    const m = model(at(angles));
    const { wrist, f } = chain(hand, angles);
    const r = wrist.r + 0.0645 * Math.sin(f); // the box behind the gripper
    const [x, y, z] = fromBody(m, part(m, 'limb_roll_link').at);
    expect(x).toBeCloseTo(hand.x + r * Math.cos(0.4), 4);
    expect(y).toBeCloseTo(r * Math.sin(0.4), 4);
    expect(z).toBeCloseTo(wrist.z + 0.0645 * Math.cos(f), 4);
  });
  it('stands on its feet, and lies on its belly with the knees up', () => {
    const up = model({ ...standing, tilt: [0, 0] });
    for (const { name } of info.legs) expect(Math.abs(footOf(up, name)[2])).toBeLessThan(0.004);
    expect(part(up, 'base_link').at[2]).toBeGreaterThan(0.09);
    const down = model({ ...lying, tilt: [0, 0] });
    const belly = part(down, 'base_link');
    expect(belly.at[2] - belly.half[2]).toBeCloseTo(0, 2);
    for (const { name } of info.legs) {
      expect(footOf(down, name)[2]).toBeLessThan(0.01);
      expect(outward(part(down, `${name}_lower_link`), [-0.06, 0, 0])[2]).toBeGreaterThan(belly.at[2] + 0.02);
    }
  });
  it('leans as the tilt sensor says, and says so when that is not known', () => {
    const [camera, foot] = ['camera_link', 'lf_foot'];
    const ahead = model({ ...standing, tilt: [0, 0.2] });
    expect(part(ahead, foot).at[2]).toBeLessThan(part(ahead, 'lr_foot').at[2] - 0.05);
    const right = model({ ...standing, tilt: [0.2, 0] });
    expect(part(right, camera).at[1]).toBeLessThan(-0.03);
    expect(part(right, 'rm_foot').at[2]).toBeLessThan(part(right, 'lm_foot').at[2] - 0.05);
    const unknown = model({ ...standing, tilt: undefined });
    expect(part(unknown, foot).at[2]).toBeCloseTo(part(unknown, 'lr_foot').at[2], 2);
    expect(notes(info, unknown)).toEqual(["The body is drawn level, because its tilt isn't known"]);
    expect(notes(info, ahead)).toEqual([]);
  });
  it('tells what is only ordered from what is measured, also when a value is old', () => {
    for (const state of [change('measured', 'lf_upper', null), change('taken', 'lf_upper', standing.now - 2)]) {
      const m = model(state);
      // everything that hangs on it is as uncertain
      expect(m.parts.filter((p) => p.sure === 'ordered').map((p) => p.link)).toEqual(['lf_upper_link', 'lf_lower_link', 'lf_foot']); // prettier-ignore
      expect(notes(info, m)[0]).toBe('Striped parts are only ordered to be there, not measured: Servo 3, left front upper leg'); // prettier-ignore
    }
    expect(model(change('taken', 'lf_upper', standing.now - 1.5)).ordered).toEqual([]);
  });
  it('draws no part of which nobody knows where it is', () => {
    const m = model(change('commanded', 'limb_elbow', null, change('measured', 'limb_elbow', null)));
    const links = m.parts.map((p) => p.link);
    expect(links).toContain('limb_shoulder_link');
    for (const link of ['limb_elbow_link', 'gripper_left_link', 'gripper_right_link', 'camera_link'])
      expect(links).not.toContain(link);
    expect(notes(info, m)).toEqual(["Left out, because the angle isn't known: Servo 21, elbow"]);
    const nothing = info.joints.map(() => null);
    expect(modelOf(info, shape, { ...standing, measured: nothing, commanded: nothing })).toBeUndefined();
  });
  it('shows a floor only with three legs to stand on it', () => {
    const without = (legs: string[]) => {
      const gone = info.joints.map((j) => legs.some((l) => j.name.startsWith(l)));
      const cut = (list: (number | null)[]) => list.map((v, i) => (gone[i] ? null : v));
      return model({ ...standing, measured: cut(standing.measured), commanded: cut(standing.commanded) });
    };
    expect(without(['lf', 'lm', 'lr']).floor).toBe(true);
    expect(without(['lf', 'lm', 'lr', 'rf']).floor).toBe(false);
  });
  it('is drawn anew for a movement, not for a value that flutters', () => {
    const m = model(standing);
    const knee = standing.measured[info.joints.findIndex((j) => j.name === 'lf_lower')] ?? 0;
    expect(looksOther(m, model(change('measured', 'lf_lower', knee + 0.004)))).toBe(false);
    expect(looksOther(m, model(change('measured', 'lf_lower', knee + 0.02)))).toBe(true);
    expect(looksOther(m, model(change('measured', 'lf_lower', null)))).toBe(true);
    expect(looksOther(m, undefined)).toBe(true);
    // the words below it change too, where the picture stays as it was
    const one = change('measured', 'lf_upper', null);
    expect(looksOther(model(one), model(change('measured', 'lf_lower', null, one)))).toBe(true);
  });
});

describe('the shapes of robot.urdf', () => {
  it('keeps box, cylinder and sphere, turned as the file says', () => {
    const { visuals } = readUrdf(`<robot name="made-up"><link name="a">
      <visual name="one"><origin rpy="0 1.5707963 0" xyz="1 2 3"/><geometry><cylinder length="0.4" radius="0.1"/></geometry></visual>
      <visual><geometry><sphere radius="0.2"/></geometry></visual>
      <collision><geometry><box size="9 9 9"/></geometry></collision></link>
      <link name="b"><visual><geometry><mesh filename="b.stl"/></geometry></visual>
      <collision><geometry><box size="2 4 6"/></geometry></collision></link></robot>`);
    expect(visuals.map((v) => [v.link, v.form, v.half])).toEqual([
      ['a', 'cylinder', [0.1, 0.1, 0.2]],
      ['a', 'sphere', [0.2, 0.2, 0.2]],
      ['b', 'box', [1, 2, 3]], // a file with a drawing is not read
    ]);
    const end = outward(visuals[0] as Part, [0, 0, 0.2]);
    [1.2, 2, 3].forEach((v, k) => expect(end[k]).toBeCloseTo(v, 5));
  });
  it('shows a robot of another kind', () => {
    const small = new FakeRobot(SMALL);
    const own = readUrdf(small.urdf);
    const m = modelOf(small.info, own, small.state());
    expect(m?.parts.length).toBe(own.visuals.length);
    expect([...belongings(small.info, own).values()].every((b) => b.to.startsWith('/legs/'))).toBe(true);
  });
});

describe('the eye', () => {
  const m = model(standing);
  const wide = 1.6;
  const first = firstEye(m, wide);
  it('sees all of the robot at first', () => {
    for (const p of m.parts)
      for (const s of [-1, 1]) {
        const seen = seenAt(first, wide, outward(p, p.half.map((h) => h * s) as Vec)) ?? [9, 9];
        expect(Math.max(...seen.map(Math.abs))).toBeLessThan(0.95);
      }
  });
  it('finds the part under the mouse, from every side', () => {
    for (const [around, link] of [[0, 'lf_lower_link'], [2.2, 'lr_lower_link'], [-1.6, 'rf_lower_link'], [0, 'camera_link']] as const) {
      const eye = turned(first, around, 0);
      const place = seenAt(eye, wide, part(m, link).at);
      expect(place && linkAt(m, eye, wide, place)).toBe(link);
    }
    // from the left the right middle leg is straight behind the left one
    const left = turned(first, Math.PI / 2 - first.around, -9);
    const place = seenAt(left, wide, part(m, 'lm_hip_link').at);
    expect(place && linkAt(m, left, wide, place)).toMatch(/^lm_/);
    expect(linkAt(m, first, wide, [-0.95, 0.95])).toBeUndefined();
  }); // prettier-ignore
  it('goes neither under the floor nor into the robot', () => {
    expect(turned(first, 0, -9).above).toBe(0);
    expect(turned(first, 0, 9).above).toBeLessThan(Math.PI / 2);
    expect(nearer(first, 1000, first).far).toBeGreaterThan(0.2);
    expect(nearer(first, 0.001, first).far).toBe(first.far * 2);
  });
  it('knows which screen a part has', () => {
    const own = belongings(info, shape);
    const to = (link: string) => own.get(link)?.to;
    expect(to('lf_foot')).toBe('/legs/lf_lower');
    expect(to('gripper_right_link')).toBe('/arm/gripper');
    expect([to('camera_link'), to('lidar_link'), to('base_link')]).toEqual(['/camera', '/lidar', undefined]);
  });
});
