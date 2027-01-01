// The model stands as the robot does. Feet: the same numbers that hold the safety program and Python to each other.
// Hand: the formulas with which the page leads the arm.
import { readFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { describe, expect, it } from 'vitest';
import { FakeRobot } from '../fake/robot.ts';
import type { State } from '../src/contract/live.out.ts';
import { chain, handOf } from '../src/robot/hand.ts';
import { belongings, belongsTo, between, dragged, firstEye, inSight, looksOther, type Model, modelOf, nearer, notes, type Part, partAt, seenAt, turned } from '../src/robot/model.ts'; // prettier-ignore
import { childOf, type Drawn, inward, outward, place, readUrdf, type Vec, withModel } from '../src/robot/shape.ts';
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
const fromBody = (m: Model, [x, y, z]: Vec): Vec => [x, y, z - originOf(m, 'base_link')[2]];
/** Where the joint of a link is: the parts are drawn from their own middles. */
const originOf = (m: Model, link: string) => {
  const [x = 0, y = 0, z = 0] = shape.visuals.find((v) => v.link === link)?.at ?? [];
  return outward(part(m, link), [-x, -y, -z]);
};
const footOf = (m: Model, leg: string) => originOf(m, `${leg}_foot`);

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
    const r = wrist.r + 0.0495 * Math.sin(f); // the joint that turns the gripper
    const [x, y, z] = fromBody(m, originOf(m, 'limb_roll_link'));
    expect(x).toBeCloseTo(hand.x + r * Math.cos(0.4), 4);
    expect(y).toBeCloseTo(r * Math.sin(0.4), 4);
    expect(z).toBeCloseTo(wrist.z + 0.0495 * Math.cos(f), 4);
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
      expect([...new Set(m.parts.filter((p) => p.sure === 'ordered').map((p) => p.link))]).toEqual(['lf_upper_link', 'lf_lower_link', 'lf_foot']); // prettier-ignore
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

describe('between two reports', () => {
  const at = (measured: (number | null)[], tilt?: [number, number]) =>
    ({ now: 1, measured, commanded: measured, tilt }) as unknown as State;
  it('is part of the way there, and at the second report in the end', () => {
    const [from, to] = [at([0, 1], [0, 0.2]), { ...at([0.4, 1], [0.1, 0]), now: 1.1 }];
    expect(between(from, to, 0.25)).toMatchObject({ now: 1.1, measured: [0.1, 1], commanded: [0.1, 1], tilt: [0.025, expect.closeTo(0.15)] }); // prettier-ignore
    expect(between(from, to, 1)).toEqual(to);
  });
  it('makes nothing up for an angle that one of the two does not know', () => {
    expect(between(at([null, 1]), at([0.4, null]), 0.5).measured).toEqual([0.4, null]);
    expect(between(at([0]), at([0], [0.1, 0]), 0.5).tilt).toEqual([0.1, 0]);
    expect(between(at([0], [0.1, 0]), at([0]), 0.5).tilt).toBeUndefined();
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
    expect([...belongings(small.info, own).values()].every((b) => b.to.startsWith('/servos/'))).toBe(true);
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
      expect(place && partAt(m, eye, wide, place)?.link).toBe(link);
    }
    // from the left the right middle leg is straight behind the left one
    const left = turned(first, Math.PI / 2 - first.around, -9);
    const place = seenAt(left, wide, part(m, 'lm_hip_link').at);
    expect(place && partAt(m, left, wide, place)?.link).toMatch(/^lm_/);
    expect(partAt(m, first, wide, [-0.95, 0.95])).toBeUndefined();
  }); // prettier-ignore
  it('drags a point upright from the side and level from above, always under the pointer', () => {
    const near: Vec = [0.15, 0.05, 0.2];
    for (const [above, kept] of [[0.3, 'side'], [1.4, 'level']] as const) {
      const eye = { ...first, above };
      const at = seenAt(eye, 1.6, near) ?? [0, 0];
      const up = dragged(eye, 1.6, [at[0], at[1] + 0.2], near) ?? near;
      expect(seenAt(eye, 1.6, up)?.[1]).toBeCloseTo(at[1] + 0.2, 6);
      if (kept === 'level') expect(up[2]).toBeCloseTo(near[2], 9);
      else {
        expect(up[2]).toBeGreaterThan(near[2] + 0.01);
        // no step toward the eye or away from it
        expect((up[0] - near[0]) * Math.cos(eye.around) + (up[1] - near[1]) * Math.sin(eye.around)).toBeCloseTo(0, 9);
      }
    }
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
    expect(to('lf_foot')).toBe('/servos/lf_lower');
    expect(to('gripper_right_link')).toBe('/servos/gripper');
    expect([to('camera_link'), to('lidar_link'), to('base_link')]).toEqual(['/camera', '/lidar', undefined]);
  });
});

describe('the robot as it looks', () => {
  const file = readFileSync(new URL('model.json', ROSPIDER));
  const drawn = JSON.parse(file.toString()) as Drawn;
  const look = withModel(shape, drawn);
  const seen = (state: State): Model => {
    const made = modelOf(info, look, state);
    if (!made) throw new Error('no model');
    return made;
  };
  const m = seen(standing);
  const servo = (name: string) => {
    const found = m.parts.find((p) => p.servo === name);
    if (!found) throw new Error(`${name} has no servo`);
    return found;
  };

  it('is small enough for the robot to send and for a phone to draw', () => {
    expect(file.length).toBeLessThan(300_000);
    expect(gzipSync(file).length).toBeLessThan(80_000);
    expect(look.visuals.length).toBe(drawn.parts.length);
    expect(look.visuals.length).toBeLessThan(120); // each is given to the graphics system by itself
    expect(look.visuals.reduce((sum, v) => sum + (v.mesh?.faces.length ?? 0), 0)).toBeLessThan(30_000);
  });
  it('has every servo once, and it opens its own screen', () => {
    const servos = look.visuals.flatMap((v) => v.servo ?? []);
    expect(servos.toSorted()).toEqual(info.joints.map((j) => j.name).toSorted());
    const own = belongings(info, look);
    for (const v of look.visuals)
      if (v.servo) expect(belongsTo(own, look, v)?.to).toBe(own.get(childOf(shape, v.servo))?.to);
    expect(belongsTo(own, look, servo('lf_hip'))?.to).toBe('/servos/lf_hip'); // screwed to the body
    expect(belongsTo(own, look, servo('gripper'))?.to).toBe('/servos/gripper');
  });
  it.each(info.joints.map((j) => j.name))('%s turns its parts as robot.urdf says, and no other', (name) => {
    const [zero, turned] = [{}, { [name]: 0.3 }].map((angles) => [place(shape, angles), place(look, angles)] as const);
    if (!zero || !turned) throw new Error();
    const moved = (which: 0 | 1, link: string) => JSON.stringify(zero[which].get(link)) !== JSON.stringify(turned[which].get(link));
    for (const link of zero[0].keys()) expect(turned[1].get(link)).toEqual(turned[0].get(link));
    const links = [...new Set(look.visuals.map((v) => v.link))];
    for (const link of links) expect(zero[1].has(link), link).toBe(true);
    const parts = links.filter((link) => moved(1, link));
    expect(parts.length).toBeGreaterThan(0);
    if (name === 'gripper') expect(parts.every((link) => link.startsWith('look_'))).toBe(true);
    else expect(parts).toEqual(links.filter((l) => moved(0, l) || (l.startsWith('look_') && moved(0, 'limb_roll_link'))));
  }); // prettier-ignore
  it('closes the jaws where the servo of the real robot met them, and keeps the fingers upright', () => {
    const inner = (angle: number) => {
      const at = place(look, { gripper: angle }).get('look_left_finger');
      const hand = place(look, {}).get('limb_roll_link');
      const jaw = look.visuals.find((v) => v.link === 'look_left_finger');
      if (!at || !hand || !jaw?.mesh) throw new Error();
      const all = jaw.mesh.points.map((p) => inward(hand, outward(at, [p[0] + jaw.at[0], p[1] + jaw.at[1], p[2] + jaw.at[2]])));
      at.turn.flat().forEach((v, k) => expect(v).toBeCloseTo(hand.turn.flat()[k] ?? NaN, 6));
      return Math.min(...all.map((p) => p[1]));
    };
    expect(inner(-0.5)).toBeCloseTo(0, 2);
    expect(inner(0)).toBeGreaterThan(0.012);
  }); // prettier-ignore
  it('stands and lies on the floor as the simple drawing does', () => {
    const [up, down] = [seen({ ...standing, tilt: [0, 0] }), seen({ ...lying, tilt: [0, 0] })];
    const low = (p: Part) => Math.min(...(p.mesh?.points.map((v) => outward(p, v)[2]) ?? []));
    for (const { joints } of info.legs) {
      const last = childOf(shape, joints.at(-1) ?? '');
      const foot = up.parts.filter((p) => p.link === last);
      expect(Math.min(...foot.map((p) => low(p)))).toBeLessThan(0.004);
    }
    for (const made of [up, down]) expect(Math.min(...made.parts.map((p) => low(p)))).toBeCloseTo(0, 6);
  });
  it('knows which servo others hide', () => {
    const eye = firstEye(m, 1.6); // from ahead and a little to the left
    expect(inSight(m, eye, 1.6, servo('lf_lower'))).toBeGreaterThan(0.5);
    expect(inSight(m, eye, 1.6, servo('limb_yaw'))).toBeLessThan(0.2); // inside the body
  });
  it('meets a part wherever one of its triangles is', () => {
    const eye = firstEye(m, 1.6);
    const one = { ...m, parts: [servo('lf_lower')] };
    for (const p of one.parts)
      for (const face of p.mesh?.faces ?? []) {
        const [a, b, c] = face.map((n) => outward(p, p.mesh?.points[n] ?? [0, 0, 0])) as [Vec, Vec, Vec];
        const inside = a.map((v, k) => 0.2 * v + 0.3 * (b[k] ?? 0) + 0.5 * (c[k] ?? 0)) as Vec;
        const at = seenAt(eye, 1.6, inside); // in front, or behind a face that is
        expect(at && partAt(one, eye, 1.6, at)?.servo).toBe('lf_lower');
      }
  }); // prettier-ignore
  it('has every servo in sight from some side, so that it can be clicked', () => {
    const first = firstEye(m, 1.6);
    const found = new Set<string | undefined>();
    for (let side = 0; side < 8; side++)
      for (const above of [0, 1])
        for (let x = -0.8; x < 0.8; x += 0.04)
          for (let y = -0.8; y < 0.8; y += 0.06)
            found.add(partAt(m, turned(first, (side * Math.PI) / 4, above), 1.6, [x, y])?.servo);
    expect(info.joints.filter((j) => !found.has(j.name)).map((j) => j.name)).toEqual([]);
    // the box around the arm's sheets has room beside them, through which one sees nothing
    const arm = m.parts.find((p) => p.link === 'limb_wrist_link');
    const side = turned(first, Math.PI / 2 - first.around, -9);
    const corner = arm && seenAt(side, 1.6, outward(arm, arm.half.map((h, k) => (k === 2 ? 0.95 : -0.95) * h) as Vec));
    expect(corner && partAt(m, side, 1.6, corner)?.link).not.toBe('limb_wrist_link');
  }); // prettier-ignore
});
