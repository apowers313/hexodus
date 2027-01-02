import { readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';
import { type Client, FakeRobot } from '../fake/robot.ts';
import type { LiveIn } from '../src/contract/live.in.ts';
import type { LiveHelloAnswer, State } from '../src/contract/live.out.ts';
import { linesOf } from '../src/robot/hand.ts';
import { History } from '../src/robot/history.ts';
import { Live, type View } from '../src/robot/live.ts';
import { floorInView, lookDown, measured, poseNow } from '../src/robot/moves.ts';
import { follow, type Mark, nearest, readScan, things } from '../src/robot/sensors.ts';
import { place, readUrdf } from '../src/robot/shape.ts';
import { leaning, tiltOf } from '../src/robot/words.ts';
import { ROSPIDER, SMALL } from './line.ts';

const robot = () => {
  const made = new FakeRobot(ROSPIDER);
  made.standNow();
  return made;
};
const view = (change: Partial<View>): View => ({ ...new Live({} as never).view, link: 'on', ...change });

describe('stored positions', () => {
  it('knows the one the arm is in, and which one shows the way ahead', () => {
    const r = robot();
    r.poseNow('carry');
    expect(poseNow(r.info, r.state())).toBe('carry');
    const shape = readUrdf(r.urdf);
    const angles = { ...measured(r.info, r.state()), ...r.info.poses.straight_up };
    expect(floorInView(r.info, shape, angles)).toBeUndefined();
    expect(lookDown(r.info, shape, angles)).toBe('look_ahead');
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
    // folded, the camera looks level and has the floor 1 m ahead at the lower edge; to look ahead it comes nearer the middle
    const shape = readUrdf(r.urdf);
    const pose = lookDown(r.info, shape, angles);
    expect(pose).toBe('look_ahead');
    const [folded, ahead] = [angles, { ...angles, ...r.info.poses.look_ahead }].map((q) =>
      floorInView(r.info, shape, q),
    );
    expect(folded).toBeGreaterThan(0.3);
    expect(ahead).toBeLessThan(folded ?? 0);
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
    const [angle, far] =
      nearest(things(scan, r.info.outline, 'lidar_link', r.shape, measured(r.info, r.state()))) ?? [];
    expect(far).toBeCloseTo(0.41, 1);
    expect(angle).toBeGreaterThan(0); // the box stands ahead, a little to the left
    expect(angle).toBeLessThan(Math.PI / 2);
  });
  it('does not take the robot itself for the nearest thing', () => {
    // the Python client is tested with the same points
    const {
      angles,
      own,
      things: real,
    } = JSON.parse(readFileSync('../tests/own_body.json', 'utf8')) as {
      angles: Record<string, number>;
      own: [number, number][];
      things: [number, number][];
    };
    const near = (points: [number, number][]) =>
      nearest(things({ points }, r.info.outline, 'lidar_link', r.shape, angles));
    expect(near(own)).toBeUndefined();
    for (const p of real) expect(near([...own, p])).toEqual(p);
  });
  it('knows how thick the parts of the real robot are', () => {
    const { real } = JSON.parse(readFileSync('../tests/own_body.json', 'utf8')) as {
      real: { moments: { angles: Record<string, number>; own: [number, number][] }[] };
    };
    expect(real.moments).toHaveLength(7);
    for (const { angles, own } of real.moments)
      expect(things({ points: own }, r.info.outline, 'lidar_link', r.shape, angles)).toEqual([]);
  });
  it('knows where a link is behind a joint that follows another', () => {
    const { follower } = JSON.parse(readFileSync('../tests/own_body.json', 'utf8')) as {
      follower: { urdf: string[]; angles: Record<string, number>; own: [number, number][]; things: [number, number][] };
    };
    const shape = readUrdf(follower.urdf.join(''));
    const near = (points: [number, number][]) => nearest(things({ points }, [], 'lidar_link', shape, follower.angles));
    expect(near(follower.own)).toBeUndefined();
    for (const p of follower.things) expect(near([...follower.own, p])).toEqual(p);
  });
  it('does not take the floor for a thing, which a lidar that leans with the body sees', () => {
    type Angles = Record<string, number>;
    const { floor } = JSON.parse(readFileSync('../tests/own_body.json', 'utf8')) as {
      floor: { moments: { what: string; measured: Angles; ordered: Angles; floor: [number, number][]; things: [number, number][] }[] };
    }; // prettier-ignore
    for (const moment of floor.moments) {
      const feet = [moment.measured, moment.ordered].map((angles) =>
        linesOf(r.shape, r.info, angles).flatMap((leg) => leg.slice(-1)),
      );
      const points = [...moment.floor, ...moment.things];
      const found = things({ points }, r.info.outline, 'lidar_link', r.shape, moment.measured, feet);
      expect(found, moment.what).toEqual(moment.things);
    }
  });
});

describe('how the body leans', () => {
  it('is said with its direction', () => {
    expect(leaning({ roll: 0, pitch: -0.15 })).toBe('back 9');
    expect(leaning({ roll: 0.001, pitch: 0.15 })).toBe('forward 9');
    expect(leaning({ roll: -0.1, pitch: 0 })).toBe('left 6');
    expect(leaning({ roll: 0.1, pitch: -0.05 })).toBe('back 3, right 6');
    expect(leaning({ roll: 0.005, pitch: -0.005 })).toBe('0');
  });
});

describe('the mark of the nearest thing', () => {
  type Point = [number, number];
  const top: [number, number, number] = [0.15, 0.1, 0.5];
  /** Ten scans a second, each the points of that moment. */
  const marks = (scans: Point[][]) => {
    let last: Mark | undefined;
    return scans.map((points, i) => (last = follow(last, points, i / 10, top)));
  };
  const times = <T>(n: number, of: (i: number) => T) => Array.from({ length: n }, (_, i) => of(i));
  it('stays on one of two things that are nearly as far', () => {
    const seen = marks(times(40, (i) => [[0, 1.5 + 0.01 * (i % 3)], [1.5, 1.5 + 0.01 * ((i + 1) % 3)]])); // prettier-ignore
    expect(new Set(seen.map((m) => m?.angle))).toEqual(new Set([0]));
  });
  it('stays on one place of a wall, though the noise makes another the nearest', () => {
    const noise = (i: number, k: number) => 0.007 * Math.sin(i * 7.3 + k * 2.9);
    const wall = (i: number) =>
      times(41, (k): Point => [(k - 20) * 0.0175, 1 / Math.cos((k - 20) * 0.0175) + noise(i, k)]);
    const seen = marks(times(50, wall));
    expect(new Set(seen.map((m) => `${m?.angle} ${m?.far}`)).size).toBe(1);
    // and it goes along when the robot does come nearer
    const walked = marks(times(50, (i) => wall(i).map(([a, d]): Point => [a, d - 0.008 * i])));
    expect(Math.abs((walked.at(-1)?.far ?? 0) - 0.6)).toBeLessThan(0.03);
  });
  it('stays on a thin thing that is missing in some scans, and not on one that is gone', () => {
    const wall: Point = [1.5, 2.1];
    const seen = marks([...times(20, (i): Point[] => (i % 5 ? [wall] : [[0, 1.6], wall])), ...times(20, () => [wall])]);
    expect(seen.slice(0, 20).every((m) => m?.angle === 0)).toBe(true);
    expect(seen.slice(21).every((m) => m?.angle === 1.5)).toBe(true); // half a second after the scan that showed it last
  });
  it('is at once on a thing that is clearly nearer', () => {
    const seen = marks(times(4, (i) => (i < 3 ? [[0, 1.5]] : [[0, 1.5], [2, 1.3]]))); // prettier-ignore
    expect(seen.map((m) => m?.angle)).toEqual([0, 0, 0, 2]);
  });
  it('never tells of anything that comes near more than a tenth too far, however fast it comes', () => {
    for (const speed of [0.1, 0.5, 1, 2, 4]) {
      const scans = times(40, (i): Point[] => [[0, 1.5 + 0.02 * (i % 2)], [1.2, Math.max(0.2, 3 - (speed * i) / 10)]]); // prettier-ignore
      marks(scans).forEach((m, i) => {
        expect(m?.far).toBeLessThanOrEqual((nearest(scans[i] ?? [])?.[1] ?? 0) / 0.9);
      });
    }
  });
  it('begins anew after a restart of the robot, whose clock begins anew', () => {
    const before = follow(undefined, [[0, 1]], 500, top);
    expect(follow(before, [[2, 3]], 1, top)).toEqual({ angle: 2, far: 3, seen: 1 });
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

it('takes turning first and acceleration second, as the robot sends them', () => {
  expect(tiltOf([[1, 0.1, 0.2, 0.3, 1, 2, 9], [2, 0.3, 0.2, 0.1, 3, 2, 11]])).toEqual({
    turn: [0.2, 0.2, 0.2], acceleration: [2, 2, 10],
  }); // prettier-ignore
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
    vi.useFakeTimers({ now: new Date(2027, 0, 1) });
    const r = robot();
    const history = new History();
    r.now = 5000;
    history.readState(r.state(), view({ hello: { boot: 'a' } as LiveHelloAnswer }), r.info);
    r.now = 10;
    history.readState(r.state(), view({ hello: { boot: 'b' } as LiveHelloAnswer }), r.info);
    expect(history.timeOf(10)).toBe(new Date(2027, 0, 1).getTime());
    vi.useRealTimers();
  });
});
