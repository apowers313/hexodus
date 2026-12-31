// The servos are drawn where they are. The numbers are those of the ROSpider specification (hardware/mechanical.md,
// data/hardware/joints.yaml), moved to the middle between the middle hips.
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { FakeRobot } from '../fake/robot.ts';
import { armSide, type Dot, fromAbove } from '../src/robot/drawing.ts';
import { readUrdf } from '../src/robot/shape.ts';
import { ROSPIDER, SMALL } from './line.ts';

const load = (folder: URL) => ({
  info: new FakeRobot(folder).info,
  shape: readUrdf(readFileSync(new URL('robot.urdf', folder), 'utf8')),
});
const { info, shape } = load(ROSPIDER);
const far = (a: Dot, b: Dot) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const closest = (dots: Dot[]) => Math.min(...dots.flatMap((a, i) => dots.slice(i + 1).map((b) => far(a, b))));

describe('from above', () => {
  const { legs } = fromAbove(info, shape);
  // ahead and left of the middle: 104.63 - 11.33, 50.63 and so on
  it.each([
    ['Left front', 0.0933, 0.0506, 45],
    ['Left middle', 0, 0.0735, 90],
    ['Left rear', -0.0935, 0.051, 135],
    ['Right front', 0.0933, -0.0506, -45],
    ['Right middle', 0, -0.0735, -90],
    ['Right rear', -0.0935, -0.051, -135],
  ])('draws the %s leg where it is', (title, ahead, left, heading) => {
    const leg = legs.find((l) => l.title === title);
    const [hip, upper, lower] = leg?.spots.map((s) => s.at) ?? [];
    if (!leg || !hip || !upper || !lower) throw new Error();
    expect(far(hip, [-left, -ahead])).toBeLessThan(0.001);
    expect(far(hip, upper)).toBeCloseTo(0.045, 3);
    expect(far(upper, lower)).toBeCloseTo(0.0713, 3);
    expect((Math.atan2(-(lower[0] - hip[0]), -(lower[1] - hip[1])) * 180) / Math.PI).toBeCloseTo(heading, 0);
    expect(far(lower, leg.foot)).toBeCloseTo(0.0099, 3);
  });
  it('keeps all 18 servos apart', () => {
    const dots = legs.flatMap((l) => l.spots.map((s) => s.at));
    expect(dots).toHaveLength(18);
    expect(closest(dots)).toBeGreaterThan(0.044);
  });
  it('draws the legs of another robot too, here two joints in each', () => {
    const small = load(SMALL);
    small.info.legs = ['fl', 'fr', 'bl', 'br'].map((name) => ({
      name, title: name, joints: [`${name}_swing`, `${name}_lift`],
      hip_at: [name.startsWith('f') ? 0.05 : -0.05, name.endsWith('l') ? 0.04 : -0.04, 0],
    })); // prettier-ignore
    const drawn = fromAbove(small.info, small.shape);
    expect(drawn.legs.map((l) => l.slot)).toEqual(['left-front', 'right-front', 'left-rear', 'right-rear']);
    expect(drawn.legs[1]?.spots.map((s) => s.at)).toEqual([[0.04, -0.05], [expect.closeTo(0.06, 4), expect.closeTo(-0.05, 4)]]); // prettier-ignore
    expect(drawn.arm).toEqual([]);
  });
});

describe('the arm from the side', () => {
  const at = (angles: Record<string, number>) => armSide(info, shape, angles);
  it('has the lengths of the specification', () => {
    const dots = at({}).spots.map((s) => s.at);
    const steps = dots.slice(1).map((d, i) => far(d, dots[i] ?? [0, 0]));
    [0.043, 0.08, 0.0806, 0.0495].forEach((length, i) => expect(steps[i]).toBeCloseTo(length, 3));
  });
  it.each(Object.keys(info.poses))(
    'keeps all six servos apart in the pose %s, wherever the base has turned',
    (pose) => {
      for (const turn of [0, 0.7, Math.PI / 2, -2]) {
        const { spots } = at({ ...info.poses[pose], limb_yaw: turn });
        expect(spots).toHaveLength(6);
        expect(closest(spots.map((s) => s.at))).toBeGreaterThan(0.029);
      }
    },
  );
  it('says where the arm points', () => {
    expect(at({}).heading).toBeCloseTo(0);
    expect(at({ limb_yaw: Math.PI / 2 }).heading).toBeCloseTo(Math.PI / 2);
    expect(at({ limb_yaw: -1 }).heading).toBeCloseTo(-1);
  });
  it('keeps every pose inside the picture', () => {
    for (const pose of Object.values(info.poses)) {
      const { spots, box } = at(pose);
      for (const {
        at: [x, y],
      } of spots) {
        expect(x > box[0] && x < box[0] + box[2]).toBe(true);
        expect(y > box[1] && y < box[1] + box[3]).toBe(true);
      }
    }
  });
});
