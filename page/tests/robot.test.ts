import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { type Client, FakeRobot } from '../fake/robot.ts';
import type { LiveIn } from '../src/contract/live.in.ts';
import type { LiveHelloAnswer, State } from '../src/contract/live.out.ts';
import { isMeasured, jointsOf, tiltOf, widen } from '../src/robot/calibration.ts';
import { History } from '../src/robot/history.ts';
import { Live, type View } from '../src/robot/live.ts';
import {
  atLimit,
  floorInView,
  lookDown,
  measured,
  moveBody,
  poseNow,
  toPose,
  turnJoint,
  walk,
} from '../src/robot/moves.ts';
import { depthAt, nearest, readScan } from '../src/robot/sensors.ts';
import { place, readUrdf } from '../src/robot/shape.ts';
import { ROSPIDER, SMALL } from './line.ts';

const robot = () => {
  const made = new FakeRobot(ROSPIDER);
  made.standNow();
  return made;
};
const view = (change: Partial<View>): View => ({ ...new Live({} as never).view, link: 'on', ...change });

describe('moves', () => {
  it('walks in the robot axes: ahead x, left y, counterclockwise', () => {
    const { info } = robot();
    const of = (way: Parameters<typeof walk>[1]) => walk(info, way, 'Fast').next(0)?.velocity;
    const [x = 0, y = 0, turn = 0] = info.max_speed ?? [];
    expect(of('forward')).toEqual([x, 0, 0]);
    expect(of('left')).toEqual([0, y, 0]);
    expect(of('turn-right')).toEqual([0, 0, -turn]);
    expect(walk(info, 'forward', 'Slow').next(0)?.velocity?.[0]).toBeCloseTo(x / 2);
  });
  it('turns a joint only as far as its limit', () => {
    const r = robot();
    const name = 'limb_shoulder';
    const motion = turnJoint(r.info, name, 1, false, () => r.state());
    const limit = r.info.joints[r.index(name)]?.limits[1] ?? 0;
    let last = -Infinity;
    for (let ms = 200; ms < 60_000; ms += 100) {
      const at = motion?.next(ms)?.joints?.[name];
      if (at === undefined) break;
      expect(at).toBeGreaterThanOrEqual(last);
      expect(at).toBeLessThanOrEqual(limit + 1e-9);
      last = at;
    }
    expect(last).toBeGreaterThan(limit - 0.1);
    expect(atLimit(r.info, name, 1, limit)).toBe(true);
    expect(atLimit(r.info, name, -1, limit)).toBe(false);
  });
  it('knows the pose of the limb and reaches another one', () => {
    const r = robot();
    r.poseNow('carry');
    expect(poseNow(r.info, r.state())).toBe('carry');
    const motion = toPose(r.info, 'look_ahead', false, () => r.state());
    const end = Object.entries(r.info.poses.look_ahead ?? {});
    for (let ms = 0; ms < 20_000; ms += 100) {
      const next = motion?.next(ms);
      if (!next) break;
      for (const [joint, at] of Object.entries(next.joints ?? {}))
        r.measured[r.index(joint)] = r.commanded[r.index(joint)] = at;
    }
    for (const [joint, at] of end) expect(r.measured[r.index(joint)]).toBeCloseTo(at, 1);
  });
  it('keeps the body inside what the robot allows', () => {
    const { info } = robot();
    const [low = 0] = info.pose_limits.height ?? [];
    let told = { height: 0.094, roll: 0, pitch: 0 };
    const motion = moveBody(info, told, 'height', -1, false, (pose) => (told = pose));
    for (let ms = 0; ms < 30_000 && motion.next(ms); ms += 100);
    expect(told.height).toBeCloseTo(low);
  });
});

describe('shape', () => {
  it('puts the feet below the body and the camera above it', () => {
    const r = robot();
    r.poseNow('carry');
    const angles = Object.fromEntries(r.info.joints.map((j, i) => [j.name, r.measured[i] ?? 0]));
    const places = place(readUrdf(r.urdf), angles);
    const camera = places.get(r.info.sensors.find((s) => s.kinds.includes('color'))?.frame ?? '');
    expect(camera?.at[2]).toBeGreaterThan(0.1);
    expect(r.stand.height).toBeCloseTo(0.094, 2);
    // folded, the camera looks level; to see the floor in front of the robot there is a pose
    const shape = readUrdf(r.urdf);
    expect(floorInView(r.info, shape, angles)).toBeUndefined();
    expect(lookDown(r.info, shape, angles)).toBe('look_down');
    expect(floorInView(r.info, shape, { ...angles, ...r.info.poses.look_down })).toBeGreaterThan(0);
  });
  it('reads a robot of another kind', () => {
    const small = new FakeRobot(SMALL);
    expect(readUrdf(small.urdf).joints.length).toBeGreaterThanOrEqual(small.info.joints.length);
    expect(small.info.actions).not.toContain('walk');
  });
});

describe('sensors', () => {
  const r = robot();
  r.poseNow('look_down');
  const item = (name: string) => {
    const sensor = r.info.sensors.find((s) => s.name === name);
    const made = sensor && r.item(sensor);
    if (!sensor || !made) throw new Error(name);
    return made.parts;
  };
  const copy = (b: Buffer | undefined) => new Uint8Array(b ?? []).buffer;
  it('finds the nearest point of a scan and where it is', () => {
    const bytes = copy(item('scan').get('scan'));
    const count = bytes.byteLength / 4;
    const scan = readScan({
      taken: 0,
      frame: 'lidar',
      parts: new Map([
        [
          'scan',
          {
            part: {
              kind: 'scan',
              as: 'raw',
              bytes: bytes.byteLength,
              count,
              first_angle: 0,
              step: (2 * Math.PI) / count,
            },
            bytes,
          },
        ],
      ]),
    } as never);
    const [angle, far] = nearest(scan, r.info.outline, 'lidar_link', r.shape, measured(r.info, r.state())) ?? [];
    expect(far).toBeCloseTo(0.41, 1);
    expect(angle).toBeGreaterThan(0); // the box stands ahead, a little to the left
    expect(angle).toBeLessThan(Math.PI / 2);
  });
  it('does not take the robot itself for the nearest thing', () => {
    // the Python client is tested with the same points
    const { angles, own, things } = JSON.parse(readFileSync('../tests/own_body.json', 'utf8')) as {
      angles: Record<string, number>;
      own: [number, number][];
      things: [number, number][];
    };
    const near = (points: [number, number][]) => nearest({ points }, r.info.outline, 'lidar_link', r.shape, angles);
    expect(near(own)).toBeUndefined();
    for (const p of things) expect(near([...own, p])).toEqual(p);
  });
  it('knows where a link is behind a joint that follows another', () => {
    const { follower } = JSON.parse(readFileSync('../tests/own_body.json', 'utf8')) as {
      follower: { urdf: string[]; angles: Record<string, number>; own: [number, number][]; things: [number, number][] };
    };
    const shape = readUrdf(follower.urdf.join(''));
    const near = (points: [number, number][]) => nearest({ points }, [], 'lidar_link', shape, follower.angles);
    expect(near(follower.own)).toBeUndefined();
    for (const p of follower.things) expect(near([...follower.own, p])).toEqual(p);
  });
  it('reads a distance out of a depth picture', () => {
    const bytes = copy(item('camera').get('depth'));
    const near = depthAt(
      {
        parts: new Map([
          ['depth', { part: { kind: 'depth', as: 'raw', bytes: bytes.byteLength, width: 256, height: 160 }, bytes }],
        ]),
      } as never,
      0.5,
      0.5,
    );
    expect(near).toBeGreaterThan(0.3);
    expect(near).toBeLessThan(1.5);
  });
});

describe('the fake robot', () => {
  it('answers as the guard does', () => {
    // tests/system/test_answers.py asks the guard itself the same
    type Step = { ask: Record<string, unknown>; answer: Record<string, unknown>; then?: Record<string, unknown> };
    const steps = JSON.parse(readFileSync('../tests/guard_answers.json', 'utf8')) as Record<
      'everybody' | 'page',
      Step[]
    >;
    const robot = new FakeRobot(ROSPIDER);
    const client: Client = { id: 1, kind: 'page', name: 'Desk', visible: true, tell: () => undefined };
    let [lease, code]: (string | undefined)[] = [];
    robot.clients.set(client.id, client);
    for (let i = 0; i < 30; i++) robot.tick();
    for (const { ask, answer, then = {} } of [...steps.everybody, ...steps.page]) {
      const { seen_ago = 0, ...more } = ask;
      const free = ['take', 'stop', 'motors_off', 'clear_stop'].includes(String(ask['t']));
      const message = {
        v: 1, seen: robot.round - Number(seen_ago), ...(!free && lease && { lease }), ...more, ...(ask['code'] === 'last' && { code }),
      }; // prettier-ignore
      const found = robot.answer(client, message as unknown as LiveIn);
      ({ lease = lease, code = code } = found);
      const expected = Object.entries(answer).map(([k, v]) => [k, v === '*' ? (expect.anything() as unknown) : v]);
      expect(found, JSON.stringify(ask)).toEqual({ now: found.now, t: 'result', ...Object.fromEntries(expected) });
      const there = () => Object.entries(then).every(([k, v]) => robot.state()[k as keyof State] === v);
      for (let i = 0; i < 600 && !there(); i++) {
        robot.tick();
        if (robot.holder) robot.holder.heard = robot.now;
      }
      expect(there(), JSON.stringify(then)).toBe(true);
    }
  });
});

describe('calibration', () => {
  const { info } = robot();
  it('measures a joint when it was turned to both ends', () => {
    const joint = info.joints[0];
    if (!joint) throw new Error();
    let spans = widen({}, { [joint.name]: 0.1 });
    expect(isMeasured(joint, spans)).toBe(false);
    spans = widen(widen(spans, { [joint.name]: joint.limits[0] }), { [joint.name]: joint.limits[1] });
    expect(spans[joint.name]).toEqual(joint.limits);
    expect(isMeasured(joint, spans)).toBe(true);
    expect(widen(spans, { [joint.name]: 0 })).toBe(spans);
  });
  it('sends ranges from the zero point on', () => {
    expect(jointsOf({ a: [-1, 2] }, { a: 0.5 })).toEqual({ a: { range: [-1.5, 1.5], zero: 0.5 } });
  });
  it('takes turning first and acceleration second, as the robot sends them', () => {
    expect(tiltOf([[1, 0.1, 0.2, 0.3, 1, 2, 9], [2, 0.3, 0.2, 0.1, 3, 2, 11]])).toEqual({
      turn: [0.2, 0.2, 0.2], acceleration: [2, 2, 10],
    }); // prettier-ignore
  });
});

describe('history', () => {
  it('writes one line for a whole walk', () => {
    const r = robot();
    const history = new History();
    const hello = { client: 1, boot: 'a' } as LiveHelloAnswer;
    const tell = (moved: [number, number, number], moving: boolean) => {
      const state = {
        ...r.state(),
        moved,
        holder: { kind: 'page' as const, name: 'Desk', client: 1, since: 0 },
        status: moving ? ('moving' as const) : ('ready' as const),
        ...(moving && {
          wish: { velocity: [0.1, 0, 0] as [number, number, number], pose: {}, joints: {}, within: 0.5 },
        }),
      };
      history.readState(state, view({ state, hello, inControl: true }), r.info);
    };
    tell([0, 0, 0], false);
    tell([0, 0, 0], true);
    tell([0.6, 0, 0], true);
    tell([1.2, 0, 0], false);
    expect(history.log.map((e) => e.text)).toEqual(['Walked forward 1.2 m']);
  });
  it('sets its clock anew when the computer of the robot was restarted', () => {
    const r = robot();
    const history = new History();
    r.now = 5000;
    history.readState(r.state(), view({ hello: { boot: 'a' } as LiveHelloAnswer }), r.info);
    r.now = 10;
    history.readState(r.state(), view({ hello: { boot: 'b' } as LiveHelloAnswer }), r.info);
    expect(Math.abs(history.timeOf(10) - Date.now())).toBeLessThan(1000);
  });
});
