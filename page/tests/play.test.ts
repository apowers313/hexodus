// What is drawn between the reports, against where the joints of the imitated robot truly were: it walks as the real one,
// its servos are as far behind, and they are read one after another.
import { describe, expect, it } from 'vitest';
import { FakeRobot } from '../fake/robot.ts';
import type { State } from '../src/contract/live.out.ts';
import { Clock, LAG, Play, READ } from '../src/robot/play.ts';
import { place, type Vec } from '../src/robot/shape.ts';
import { ROSPIDER } from './line.ts';

const robot = new FakeRobot(ROSPIDER);
const { info } = robot;
const KNEE = robot.index('lf_lower');

interface Told {
  state: State;
  /** where the joints are */
  truth: (number | null)[];
}
/** Three seconds of a walk, round by round. `hold`: something keeps the joint of this number where it is. */
function walk(velocity: [number, number, number], hold?: number): Told[] {
  const robot = new FakeRobot(ROSPIDER);
  const client = { id: 1, kind: 'page' as const, name: 'Desk', visible: true, tell: () => undefined };
  robot.standNow();
  robot.clients.set(1, client);
  const { lease } = robot.answer(client, { v: 1, t: 'take', seen: robot.round });
  robot.answer(client, { v: 1, t: 'arm', lease: lease ?? '', seen: robot.round });
  const held = robot.measured[hold ?? 0] ?? 0;
  return Array.from({ length: 90 }, () => {
    robot.answer(client, { v: 1, t: 'wish', lease: lease ?? '', seen: robot.round, velocity, within: 0.5 });
    robot.tick();
    const state = robot.state();
    const truth = [...robot.measured];
    if (hold === undefined) return { state, truth };
    truth[hold] = held;
    return { state: { ...state, measured: state.measured.map((v, i) => (i === hold ? held : v)) }, truth };
  });
}
/** The joints as they are drawn, a report every third round, beside where they truly were at the time that is drawn. */
function played(told: Told[]) {
  const play = new Play();
  const out: { drawn: State; truth: (number | null)[] }[] = [];
  told.forEach(({ state }, n) => {
    if (n % 3 === 0) play.add(state);
    const then = told[n - 3];
    const drawn = play.at(then?.state.now ?? 0);
    if (n > 30 && then && drawn) out.push({ drawn, truth: then.truth });
  });
  return out;
}
const feet = (angles: (number | null)[]): Vec[] => {
  const at = place(robot.shape, Object.fromEntries(info.joints.map((j, i) => [j.name, angles[i] ?? 0])));
  return info.legs.map((leg) => at.get(`${leg.name}_foot`)?.at ?? [0, 0, 0]);
};
const apart = (a: readonly number[] = [], b: readonly number[] = []) => Math.hypot(...a.map((v, k) => v - (b[k] ?? 0)));

describe('a walk', () => {
  it.each([[[0.05, 0, 0]], [[-0.075, 0, 0]], [[0, 0.04, 0]], [[0, 0, 0.25]]] as [[number, number, number]][])(
    'at %j is drawn as it is, and no foot slides that stands',
    (velocity) => {
      let before: { on: Vec[]; down: boolean[] } | undefined;
      let [worst, slid, steps] = [0, 0, 0];
      for (const { drawn, truth } of played(walk(velocity))) {
        const [seen, is] = [feet(drawn.measured), feet(truth)];
        seen.forEach((foot, i) => (worst = Math.max(worst, apart(foot, is[i]))));
        const low = Math.min(...is.map((p) => p[2]));
        const down = is.map((p) => p[2] < low + 0.002);
        const [x, y, turn] = drawn.moved;
        const [c, s] = [Math.cos(turn), Math.sin(turn)];
        const on = seen.map(([a, b]): Vec => [x + a * c - b * s, y + a * s + b * c, 0]);
        on.forEach((foot, i) => {
          if (!down[i] || !before?.down[i]) return;
          slid += apart(foot, before.on[i]);
          steps += 1;
        });
        before = { on, down };
      }
      expect(worst).toBeLessThan(0.008); // meters; the last angles that were read are off by 0.03
      expect(slid / steps).toBeLessThan(0.0007); // meters in a round, in which the body goes 0.0017 and more
    },
  );
});

describe('a joint that does not follow', () => {
  it('is drawn where it is held, however it is ordered to move', () => {
    const told = walk([0.05, 0, 0], KNEE);
    const all = told.map(({ state }) => state.commanded[KNEE] ?? 0);
    expect(Math.max(...all) - Math.min(...all)).toBeGreaterThan(0.3);
    for (const { drawn, truth } of played(told).slice(15))
      expect(Math.abs((drawn.measured[KNEE] ?? 9) - (truth[KNEE] ?? 0))).toBeLessThan(0.01);
  });
  const at = (now: number, more: Partial<State>) => ({
    ...robot.state(),
    now,
    taken: info.joints.map(() => now),
    ...more,
  });
  const all = (v: number | null) => info.joints.map(() => v);
  it('is where it was read when it has let go, has no order, or stands beside it', () => {
    for (const [more, is] of [
      [{ commanded: all(0.5), measured: all(0.1), holding: all(null).map(() => false) }, 0.1],
      [{ commanded: all(null), measured: all(0.1) }, 0.1],
      [{ commanded: all(0.5), measured: all(0.46) }, 0.46],
      [{ commanded: all(0.5), measured: all(-0.3) }, -0.3],
      [{ commanded: all(0.5), measured: all(null) }, null],
    ] as const) {
      const play = new Play();
      for (let n = 0; n < 9; n++) play.add(at(n / 10, more));
      const { measured } = play.at(0.8 + READ) ?? {};
      if (is === null) expect(measured?.[KNEE]).toBeNull();
      else expect(measured?.[KNEE]).toBeCloseTo(is, 6);
    }
  }); // prettier-ignore
  it('forgets what was when the robot begins anew', () => {
    const play = new Play();
    play.add(at(500, { commanded: all(1), measured: all(1) }));
    play.add(at(3, { commanded: all(0.2), measured: all(0.2) }));
    expect(play.at(3)?.measured[KNEE]).toBeCloseTo(0.2, 6);
  });
});

describe('the clock of the picture', () => {
  /** Reports of every 0.1 s that come so much later, and a picture every 1/60 s: the time that each shows. */
  const run = (late: (n: number) => number) => {
    const clock = new Clock();
    const shown: number[] = [];
    let [n, last] = [0, 0];
    for (let here = 100; here < 106; here += 1 / 60) {
      for (; 100 + n / 10 + late(n) <= here; n++) clock.hear((last = 7 + n / 10), here);
      shown.push(clock.go(here, last + LAG));
    }
    return shown;
  };
  it('runs evenly though the reports do not', () => {
    const shown = run((n) => ((n * 7) % 5) / 125).slice(60); // up to 32 ms late
    const steps = shown.slice(1).map((v, i) => v - (shown[i] ?? 0));
    expect(Math.min(...steps)).toBeGreaterThan(0.6 / 60);
    expect(Math.max(...steps)).toBeLessThan(1.4 / 60);
    expect(7 + 6 - (shown.at(-1) ?? 0)).toBeLessThan(0.15);
  });
  it('stands when nothing is known any more, never goes back, and catches up without a jump', () => {
    const shown = run((n) => (n > 20 && n < 26 ? 2.6 - n / 10 : 0));
    const steps = shown.slice(1).map((v, i) => v - (shown[i] ?? 0));
    expect(Math.min(...steps)).toBe(0);
    expect(Math.max(...steps)).toBeLessThan(2.1 / 60);
    expect(7 + 6 - (shown.at(-1) ?? 0)).toBeLessThan(0.15);
  });
});
