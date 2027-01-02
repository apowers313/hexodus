import { describe, expect, it } from 'vitest';
import { FakeRobot } from '../fake/robot.ts';
import type { RobotInfo } from '../src/contract/http.ts';
import {
  aimAt,
  type Angles,
  arc,
  type Body,
  chain,
  DEG,
  handOf,
  landing,
  lead,
  legLines,
  lowest,
  pushed,
  sinks,
  slide,
  standing,
  tipOf,
  touches,
  wayTo,
  worse,
} from '../src/robot/hand.ts';
import { inward, outward, place, type Place, readUrdf } from '../src/robot/shape.ts';
import { ROSPIDER, SMALL } from './line.ts';

const made = (folder = ROSPIDER) => {
  const robot = new FakeRobot(folder);
  robot.standNow();
  const shape = readUrdf(robot.urdf);
  const angles: Angles = Object.fromEntries(robot.info.joints.map((j, i) => [j.name, robot.commanded[i] ?? 0]));
  return {
    info: robot.info,
    shape,
    angles,
    hand: handOf(robot.info, shape),
    around: standing(shape, robot.info, angles),
  };
};
const all = () => {
  const { hand, around, ...more } = made();
  if (!hand || !around) throw new Error('no arm, or no feet');
  return { hand, around, ...more };
};
const title = (info: RobotInfo) => (n: string) => info.joints.find((j) => j.name === n)?.title ?? n;
const DT = 0.05;

describe('the hand', () => {
  it('is where the drawing of the robot has it', () => {
    const { hand, shape, angles, info } = all();
    for (const pose of Object.values(info.poses)) {
      const q = { ...angles, ...pose, [hand.yaw]: 0.4 };
      const at = place(shape, q).get('gripper_tip')?.at ?? [];
      const { r, z } = chain(hand, q).tip;
      expect(at[0]).toBeCloseTo(hand.x + r * Math.cos(0.4), 4);
      expect(at[1]).toBeCloseTo(hand.y + r * Math.sin(0.4), 4);
      expect(at[2]).toBeCloseTo(z, 4);
    }
  });
  it('is led to any point around the robot, and stops where something bars it', () => {
    const { hand, around, angles, info } = all();
    const from = { ...angles, ...info.poses.look_ahead };
    const go = (to: [number, number, number]) => {
      let [q, why] = [from, ''];
      for (let step = 0; step < 80; step++) {
        const next = lead(hand, title(info), q, aimAt(hand, q, to), 0, around, 0.1);
        expect(worse(hand, next.q, q, around)).toBe('');
        for (const [name, [low, high]] of Object.entries(hand.limits)) {
          expect(next.q[name]).toBeGreaterThanOrEqual(low);
          expect(next.q[name]).toBeLessThanOrEqual(high);
        }
        [q, why] = [next.q, next.why];
      }
      return { off: Math.hypot(...tipOf(hand, q).map((v, k) => v - (to[k] ?? 0))), why };
    };
    for (const to of [[0.25, 0.1, 0.15], [0.2, -0.15, 0.2], [0.1, 0.2, 0.25]] as const) expect(go([...to]).off).toBeLessThan(0.003);
    expect(go([0.6, 0, 0.2]).why).toBe('Arm at full reach');
    const into = go([0, 0, 0]);
    expect(into.off).toBeGreaterThan(0.03);
    expect(into.why).toMatch(/^The hand would hit|is at its limit$/);
  }); // prettier-ignore
  /** Leads the finger along these places, 5 mm a step, and waits for the hand at each. Everything that holds on every step is asked here. */
  const follow = (start: Angles, way: [number, number, number][], each?: (q: Angles) => void, name = '') => {
    const { hand, around, info } = all();
    let q = start;
    let finger = tipOf(hand, q);
    for (const to of way)
      for (let k = 0, still = 0; k < 400 && still < 3; k++) {
        const far = Math.hypot(...to.map((v, i) => v - (finger[i] ?? 0)));
        finger = finger.map((v, i) => v + ((to[i] ?? 0) - v) * Math.min(1, 0.005 / Math.max(far, 1e-9))) as typeof finger;
        const next = lead(hand, title(info), q, aimAt(hand, q, finger), 0, around, DT).q;
        expect(worse(hand, next, q, around), name).toBe('');
        for (const n of hand.tilts) expect(Math.abs((next[n] ?? 0) - (q[n] ?? 0)), name).toBeLessThanOrEqual(90.01 * DEG * DT);
        const [a, b] = [tipOf(hand, q), tipOf(hand, next)];
        expect(Math.hypot(...a.map((v, i) => v - (b[i] ?? 0))), `${name}: no jump`).toBeLessThan(0.02);
        still = Object.keys(q).some((n) => Math.abs((next[n] ?? 0) - (q[n] ?? 0)) > 1e-4) || far > 0.005 ? 0 : still + 1;
        q = next;
        each?.(q);
      }
    return { q, off: Math.hypot(...tipOf(hand, q).map((v, i) => v - (way.at(-1)?.[i] ?? 0))) };
  }; // prettier-ignore
  /** how high the elbow is over the line from the shoulder to the tip, in meters */
  const arched = (hand: NonNullable<ReturnType<typeof handOf>>, q: Angles) => {
    const { shoulder, elbow, tip } = chain(hand, q);
    const [r, z] = [tip.r, tip.z - shoulder.z];
    return ((elbow.z - shoulder.z) * r - elbow.r * z) / Math.hypot(r, z);
  };
  it('led from every stored position to the floor before the feet, gets there in one arc', () => {
    const { hand, around, angles, info } = all();
    for (const [pose, stored] of Object.entries(info.poses))
      for (const ahead of [0.14, 0.18, 0.22, 0.26]) {
        const name = `${pose} to ${ahead}`;
        const { off, q } = follow({ ...angles, ...stored }, [[ahead, 0, 0.033 - around.body.height]], undefined, name);
        expect(off, name).toBeLessThan(0.006);
        expect(arched(hand, q), name).toBeGreaterThan(0.03);
      }
  });
  it('led down at the front edge of the body, or through the body, goes round it and not into it', () => {
    const { around, angles, info } = all();
    const low = 0.033 - around.body.height;
    // from Fold straight down, 2 mm before the body, and then out: it stopped 130 mm over the floor
    const down = follow({ ...angles, ...info.poses.carry }, [[0.121, 0, low], [0.16, 0, low]]);
    expect(down.off).toBeLessThan(0.006);
    // from one front corner to the other behind the front legs, all at a height where legs and lidar are
    const through = follow({ ...angles, ...info.poses.look_down }, [[0.2, 0.05, low + 0.03], [0.02, 0.2, 0.11], [0.2, -0.05, low + 0.03]]);
    expect(through.off).toBeLessThan(0.006);
  }); // prettier-ignore
  it('keeps one bend of the elbow wherever it is led with room around it, and comes back pointing as before', () => {
    const { hand, angles, info } = all();
    const start: Angles = { ...angles, ...info.poses.reach_down };
    const from = tipOf(hand, start);
    const bend = (q: Angles) => (chain(hand, q).f2 - chain(hand, q).f1) / DEG;
    let least = 180;
    const see = (q: Angles) => (least = Math.min(least, bend(q)));
    const { q } = follow(start, [[0.2, 0, 0.1], [0.24, 0, 0.16], [0.24, 0, 0], from], see); // prettier-ignore
    expect(least).toBeGreaterThan(60);
    expect(bend(q)).toBeGreaterThan(75);
    expect(bend(q)).toBeLessThan(85);
    expect(Math.abs(chain(hand, q).f - chain(hand, start).f) / DEG).toBeLessThan(5);
  });
  it('comes down from Straight up bending its elbow up, whichever way it is turned first', () => {
    const { hand, angles, info } = all();
    for (const turn of [0, 0.7, -0.7, 1.5, -1.5]) {
      const { off, q } = follow({ ...angles, ...info.poses.straight_up, [hand.yaw]: turn }, [[0.18, 0, 0]], undefined, `${turn}`);
      expect(off, `${turn}`).toBeLessThan(0.006);
      expect(arched(hand, q), `${turn}`).toBeGreaterThan(0.05);
    }
  }); // prettier-ignore
  it('pushed sideways over a front leg rises, and behind it is back at its height', () => {
    const { hand, around, angles, info } = all();
    let q: Angles = { ...angles, ...info.poses.look_down, [hand.yaw]: 86 * DEG };
    q = follow(q, [[hand.x + 0.01, 0.17, 0.1]]).q;
    const level = 0.02; // lower than it can be over the leg
    let highest = -1;
    for (let k = 0; k < 400 && (q[hand.yaw] ?? 0) > 0; k++) {
      const next = pushed(hand, title(info), q, { turn: -1, r: 0, z: 0 }, level, 0, around, DT, { pace: 0.07, swing: 0.5 });
      expect(worse(hand, next.q, q, around)).toBe('');
      q = next.q;
      highest = Math.max(highest, tipOf(hand, q)[2]);
    }
    expect(q[hand.yaw]).toBeLessThanOrEqual(0);
    expect(highest).toBeGreaterThan(0.07);
    expect(tipOf(hand, q)[2]).toBeCloseTo(level, 2);
  }); // prettier-ignore
  it('led to a place that it cannot have, comes to rest near it and does not go to and fro', () => {
    const { hand, around, angles, info } = all();
    const places: [number, number, number][] = [[0.3, 0.1, -0.05], [0, 0.15, 0], [0.06, -0.02, 0.06], [-0.1, 0.1, 0.1]]; // prettier-ignore
    for (const [pose, stored] of Object.entries(info.poses))
      for (const to of places) {
        let q: Angles = { ...angles, ...stored };
        const on = () => lead(hand, title(info), q, aimAt(hand, q, to), 0, around, DT).q;
        for (let k = 0; k < 400; k++) q = on();
        for (let k = 0; k < 20; k++) {
          const next = on();
          for (const n of hand.tilts) expect(next[n], `${pose} to ${to.join()}`).toBeCloseTo(q[n] ?? NaN, 3);
          q = next;
        }
      }
  });
  it('pushed down from any stored position comes to the floor before the feet, and rests there', () => {
    const { hand, around, angles, info } = all();
    for (const [pose, stored] of Object.entries(info.poses)) {
      let q: Angles = { ...angles, ...stored };
      const push = () =>
        pushed(hand, title(info), q, { turn: 0, r: 0, z: -1 }, 0, 0, around, DT, { pace: 0.07, swing: 0.5 });
      for (let k = 0; k < 240; k++) q = push().q; // it stopped at the body from Fold and from Straight up
      expect(lowest(hand, q, around.body), pose).toBeLessThan(0.008);
      const { q: next, why } = push();
      expect(why, pose).toBe('The hand is at the floor');
      for (const n of hand.tilts) expect(next[n], pose).toBeCloseTo(q[n] ?? NaN, 3);
    }
  });
  it('tilts as it is asked to, also where that straightens the elbow', () => {
    const { hand, around, angles, info } = all();
    let { q } = follow({ ...angles, ...info.poses.reach_down }, [[0.23, 0, 0.006]]);
    const { f } = chain(hand, q);
    for (let k = 0; k < 10; k++) q = slide(hand, title(info), q, { r: 0, z: 0 }, chain(hand, q).f + DEG / 2, around, DT, true).q ?? q; // prettier-ignore
    expect((chain(hand, q).f - f) / DEG).toBeCloseTo(5, 1);
  });
  it('is not led on a robot without such an arm', () => {
    expect(made(SMALL).hand).toBeUndefined();
    const { info, shape } = all();
    const askew = {
      ...shape,
      joints: shape.joints.map((j) =>
        j.name === 'limb_elbow' ? { ...j, axis: [1, 0, 0] as [number, number, number] } : j,
      ),
    };
    expect(handOf(info, askew)).toBeUndefined();
  });
  it('goes the way that was asked for, inside the limits, touching nothing', () => {
    const { hand, around, angles, info } = all();
    for (const pose of Object.values(info.poses))
      for (const [r, z] of [
        [1, 0],
        [-1, 0],
        [0, 1],
        [0, -1],
      ] as const) {
        let q: Angles = { ...angles, ...pose };
        const from = chain(hand, q);
        const before = touches(hand, q, around);
        for (let k = 0; k < 200; k++) {
          const was = chain(hand, q).tip;
          const next = slide(hand, title(info), q, { r: r * 0.004, z: z * 0.004 }, from.f, around, DT);
          if (!next.q) {
            expect(next.why).toBeTruthy();
            break;
          }
          const now = chain(hand, next.q).tip;
          expect((now.r - was.r) * r + (now.z - was.z) * z).toBeGreaterThan(-1e-9);
          for (const [n, [low, high]] of Object.entries(hand.limits)) {
            expect(next.q[n]).toBeGreaterThanOrEqual(low);
            expect(next.q[n]).toBeLessThanOrEqual(high);
          }
          q = next.q;
        }
        for (const [part, deep] of touches(hand, q, around)) expect(deep).toBeLessThan((before.get(part) ?? 0) + 1e-3);
      }
  });
  it('comes back from as far out as it goes, from every stored position, and the floor is what bars it there', () => {
    const { hand, around, angles, info } = all();
    for (const [name, pose] of Object.entries(info.poses)) {
      const start = { ...angles, ...pose };
      const { f } = chain(hand, start);
      const go = (from: Angles, r: number, z: number) => {
        let [q, why] = [from, ''];
        for (let i = 0; i < 400; i++) {
          const next = slide(hand, title(info), q, { r, z }, f, around, DT);
          if (!next.q) return { q, why: next.why ?? '' };
          [q, why] = [next.q, ''];
          if (r < 0 && chain(hand, q).tip.r < 0.18) break;
        }
        return { q, why };
      };
      const back = go(go(start, 0.002, 0).q, -0.002, 0);
      if (name !== 'straight_up') expect(back.why, name).toBe('');
      expect(chain(hand, back.q).tip.r, name).toBeLessThan(0.23);
    }
    for (const r of [0.15, 0.2, 0.25, 0.28]) {
      let [q, why] = [{ ...angles, ...info.poses['reach_down'] }, ''];
      for (let i = 0; i < 400 && Math.abs(chain(hand, q).tip.r + hand.x - r) > 0.002; i++)
        q = slide(hand, title(info), q, { r: Math.sign(r - hand.x - chain(hand, q).tip.r) * 0.002, z: 0 }, Math.PI, around, DT).q ?? q; // prettier-ignore
      for (let i = 0; i < 400 && !why; i++) {
        const next = slide(hand, title(info), q, { r: 0, z: -0.002 }, chain(hand, q).f, around, DT);
        [q, why] = [next.q ?? q, next.why ?? ''];
      }
      expect(why, String(r)).toBe('The hand is at the floor');
    }
  });
  it('comes to the floor from every stored position: out past the body, then down', () => {
    const { hand, around, angles, info } = all();
    for (const [pose, at] of Object.entries(info.poses)) {
      let q: Angles = { ...angles, ...at };
      const { f } = chain(hand, q);
      const go = (r: number, z: number, there: () => boolean) => {
        for (let k = 0; k < 600 && !there(); k++) {
          const next = slide(hand, title(info), q, { r, z }, f, around, DT);
          if (next.why && !next.q) return next.why;
          q = next.q ?? q;
        }
        return '';
      };
      const out = go(0.004, 0, () => chain(hand, q).tip.r > 0.22);
      expect(chain(hand, q).tip.r, `${pose}, out: ${out}`).toBeGreaterThan(0.17);
      const down = go(0, -0.004, () => false);
      expect(chain(hand, q).tip.z + around.body.height, `${pose}, down: ${down}`).toBeLessThan(0.05);
    }
  });
  it('pushed out until it stops and pulled in again comes back at its height, from every stored position', () => {
    const { hand, around, angles, info } = all();
    const led = Object.entries(info.poses).filter(([, at]) => at[hand.tilts[1]]); // not from the straight arm
    expect(led.length).toBeGreaterThan(4);
    for (const [pose, at] of led) {
      let q: Angles = { ...angles, ...at };
      const from = chain(hand, q);
      const go = (r: number) => {
        let near = 9;
        for (let k = 0; k < 600; k++) {
          const next = slide(hand, title(info), q, { r, z: 0 }, from.f, around, DT);
          if (!next.q) return near;
          q = next.q;
          if (r < 0 && chain(hand, q).tip.r + hand.x < 0.18) return near;
          near = Math.min(near, Math.abs(q[hand.tilts[1]] ?? 0));
        }
        throw new Error('no end');
      };
      expect(go(0.002), pose).toBeGreaterThan(19.9 * DEG);
      go(-0.002);
      const back = chain(hand, q).tip;
      expect(back.r + hand.x, pose).toBeLessThan(0.181);
      expect(Math.abs(back.z - from.tip.z), pose).toBeLessThan(0.06);
    }
  });
  it('at the floor says so, wherever the floor can be reached', () => {
    const { hand, around, angles, info } = all();
    for (const ahead of [0.15, 0.17, 0.19, 0.21, 0.23, 0.25, 0.27]) {
      let q: Angles = { ...angles, ...info.poses.reach_down };
      const { f } = chain(hand, q);
      let why = '';
      for (let k = 0; k < 400 && !why; k++) {
        const left = ahead - hand.x - chain(hand, q).tip.r;
        const level = Math.abs(left) > 0.001;
        const next = slide(hand, title(info), q, { r: level ? Math.sign(left) * 0.001 : 0, z: level ? 0 : -0.002 }, f, around, DT); // prettier-ignore
        q = next.q ?? q;
        if (!next.q) why = next.why ?? '';
      }
      expect(why, `${ahead}`).toBe('The hand is at the floor');
    }
  });
  it('led down from Reach down until the floor stops it, hardly changes its direction, and then goes on along the floor', () => {
    const { hand, around, angles, info } = all();
    for (const ahead of [0.15, 0.18, 0.21, 0.23, 0.25]) {
      let q: Angles = { ...angles, ...info.poses.reach_down };
      const go = (r: number, z: number, there = () => false) => {
        for (let k = 0; k < 600 && !there(); k++) {
          const { tip } = chain(hand, q);
          const next = slide(hand, title(info), q, { r, z }, arc(hand, tip.r, tip.z), around, DT);
          if (!next.q) return next.why;
          q = next.q;
        }
        return '';
      };
      const over = () => ahead - hand.x - chain(hand, q).tip.r;
      go(0.001 * Math.sign(over()), 0, () => Math.abs(over()) < 0.001);
      const from = chain(hand, q);
      expect(go(0, -0.002), `${ahead}`).toBe('The hand is at the floor');
      const low = chain(hand, q);
      expect(Math.abs(low.f - from.f), `${ahead}`).toBeLessThan((ahead < 0.22 ? 4 : 12) * DEG); // as its arc has it
      expect(lowest(hand, q, around.body), `${ahead}`).toBeLessThan(0.006);
      const way = ahead < 0.2 ? 1 : -1; // to where the floor goes on
      go(0.001 * way, -0.001, () => (chain(hand, q).tip.r - low.tip.r) * way > 0.01);
      expect((chain(hand, q).tip.r - low.tip.r) * way, `${ahead}`).toBeGreaterThan(0.01);
      expect(Math.abs(chain(hand, q).tip.z - low.tip.z), `${ahead}`).toBeLessThan(0.002);
    }
  });
  it('shows where the open jaws come down: under the hand that points down, and nowhere while it looks ahead', () => {
    const { hand, shape, around, angles, info } = all();
    const marks = (q: Angles) => landing(hand, info, shape, { ...angles, ...q }, around.body);
    const lines = marks({ ...info.poses.reach_down });
    expect(lines).toHaveLength(2);
    for (const [k, line] of lines.entries())
      for (const [x, y, z] of line) {
        expect(Math.abs(x - 0.18)).toBeLessThan(0.016);
        expect(y).toBeCloseTo(k ? -0.027 : 0.027, 2); // 54 mm from jaw to jaw
        expect(z).toBeCloseTo(-around.body.height, 3);
      }
    const turned = marks({ ...info.poses.reach_down, limb_roll: 90 * DEG })[0]?.[0];
    expect(Math.abs(turned?.[1] ?? 9)).toBeLessThan(0.016); // with the wrist
    expect(marks({ ...info.poses.look_ahead })).toEqual([]);
  });
  it('never brings any part of arm, camera or gripper into the floor or the body, however thick it is', () => {
    const { hand, around, angles, info, shape } = all();
    const under = (link: string): boolean =>
      link === 'limb_elbow_link' || shape.joints.some((j) => j.child === link && under(j.parent));
    const moving = shape.solids.filter((s) => under(s.link));
    expect(moving.length).toBeGreaterThan(6);
    const base = shape.solids.filter((s) => s.link === shape.root);
    const lowest = (q: Angles) => {
      const places = place(shape, q);
      let [z, deep] = [9, -9];
      for (const { link, at, half } of moving)
        for (let k = 0; k < 8; k++) {
          const side = (i: 0 | 1 | 2) => at[i] + (k & (1 << i) ? half[i] : -half[i]);
          const p = outward(places.get(link) as Place, [side(0), side(1), side(2)]);
          z = Math.min(z, p[2] + around.body.height);
          for (const b of base)
            deep = Math.max(deep, Math.min(...([0, 1, 2] as const).map((i) => b.half[i] - Math.abs(p[i] - b.at[i]))));
        }
      return [z, deep] as const;
    };
    for (const [name, pose] of Object.entries(info.poses))
      for (const roll of [0, 1.57])
        for (const f of [90, 130, 180])
          for (const yaw of [0, 1.9]) {
            let q: Angles = { ...angles, ...pose, limb_roll: roll, [hand.yaw]: yaw };
            const go = (r: number, z: number, there: () => boolean) => {
              for (let k = 0; k < 400 && !there(); k++) {
                const next = slide(hand, title(info), q, { r, z }, f * DEG, around, DT);
                if (!next.q) return;
                q = next.q;
              }
            };
            go(0.004, 0, () => chain(hand, q).tip.r > 0.2);
            go(0, -0.004, () => false);
            go(-0.004, 0, () => false);
            for (const gripper of [-0.5, 0, 0.36, 0.71]) {
              const [z, deep] = lowest({ ...q, gripper });
              expect(z, `${name}, ${f}, ${roll}, ${gripper}: floor`).toBeGreaterThan(0);
              // the safety program refuses what comes nearer than 5 mm
              expect(deep, `${name}, ${f}, ${roll}, ${gripper}: body`).toBeLessThan(-0.004);
            }
          }
  });
  it('stops before camera or jaws are inside a leg, led one joint after the other from straight up', () => {
    const { hand, around, angles, info, shape } = all();
    const legs = info.legs.flatMap((leg) => leg.joints.map((n) => shape.joints.find((j) => j.name === n)?.child ?? ''));
    const moving = shape.solids.filter((s) => /^(limb_(wrist|roll)|gripper|camera)/.test(s.link));
    const walls = shape.solids.filter((s) => legs.includes(s.link));
    expect([moving.length, walls.length].every((n) => n > 5)).toBe(true);
    /** how deep any point of the hand lies in the box of a leg, as both are drawn */
    const deepest = (q: Angles) => {
      const places = place(shape, q);
      const grid = [-1, -0.75, -0.5, -0.25, 0, 0.25, 0.5, 0.75, 1];
      let deep = 0;
      for (const { link, at, half } of moving)
        for (const x of grid)
          for (const y of grid)
            for (const z of grid) {
              const own: [number, number, number] = [at[0] + x * half[0], at[1] + y * half[1], at[2] + z * half[2]];
              const p = outward(places.get(link) as Place, own);
              for (const w of walls) {
                const seen = inward(places.get(w.link) as Place, p);
                deep = Math.max(
                  deep,
                  Math.min(...([0, 1, 2] as const).map((i) => w.half[i] - Math.abs(seen[i] - w.at[i]))),
                );
              }
            }
      return deep;
    };
    const joints = [hand.yaw, ...hand.tilts, hand.roll ?? ''];
    for (const [gripper, ...goal] of [
      [-0.45, 1.21, -1.12, -1.31, -0.52, -1.79], // the camera would be 8 mm inside the left front leg
      [1.06, -1.28, -0.67, -1.52, -1.11, -0.08], // the left jaw 15 mm inside the right front hip
      [0.81, 1.07, -0.69, -1.69, 0.19, 0.63],
      [1.2, -1.81, -0.7, -1.82, -0.47, -0.11],
      [0.63, 1.58, -1.19, -1.39, -0.38, -1.3],
    ] as [number, ...number[]][]) {
      let q: Angles = { ...angles, ...info.poses.straight_up, gripper };
      let why = '';
      joints.forEach((n, i) => {
        const steps = Math.ceil(Math.abs((goal[i] ?? 0) - (q[n] ?? 0)) / (0.75 * DEG)) || 1;
        const by = ((goal[i] ?? 0) - (q[n] ?? 0)) / steps;
        for (let k = 0; k < steps; k++) {
          const to = { ...q, [n]: (q[n] ?? 0) + by };
          const hits = worse(hand, to, q, around);
          why ||= hits;
          if (!hits) q = to;
        }
      });
      expect(why, goal.join(' ')).toMatch(/^The hand would hit the (left|right) (front|middle) leg$/);
      expect(deepest(q), goal.join(' ')).toBeLessThan(0.001);
    }
  });
  it('finds a way from every stored position to every other, and touches nothing on it', () => {
    const { hand, around, angles, info } = all();
    for (const [one, from] of Object.entries(info.poses))
      for (const [two, to] of Object.entries(info.poses)) {
        const found = wayTo(hand, { ...angles, ...from }, to, around);
        expect(found.way, `${one} to ${two}: ${found.why ?? ''}`).toBeDefined();
      }
  });
  it('goes by way of the raised arm where the straight way is barred, and says so when that is barred too', () => {
    const { hand, around, angles, info } = all();
    const [yaw, s, e, w] = [hand.yaw, ...hand.tilts];
    // the hand hangs beside the front left leg, low; the other side of the robot is the goal
    const low = { ...angles, [yaw]: 1.3, [s]: -0.8, [e]: -1.0, [w]: -0.6 };
    const found = wayTo(hand, low, { ...info.poses.look_ahead, [yaw]: -1.3, [s]: -0.8, [e]: -1.0, [w]: -0.6 }, around);
    expect(found.way).toHaveLength(2);
    expect(found.way?.[0]?.[s]).toBe(0);
    const roof = {
      ...hand,
      boxes: [
        ...hand.boxes,
        { name: 'roof', low: [-1, -1, 0.3] as [number, number, number], high: [1, 1, 0.4] as [number, number, number] },
      ],
    };
    expect(wayTo(roof, low, { [yaw]: -1.2 }, around).why).toMatch(
      /^The hand (would hit|is at) .*\. Raise the hand first\.$/,
    );
  });
  it('may leave what it already touches, and not go deeper', () => {
    const { hand, around, angles } = all();
    const [s, e, w] = hand.tilts;
    const at = (deep: number) => ({ ...angles, [hand.yaw]: 0, [s]: 0.6 - deep, [e]: -1.9, [w]: -1.6 });
    expect([...touches(hand, at(0.2), around).keys()].length).toBeGreaterThan(0);
    expect(worse(hand, at(0.25), at(0.2), around)).not.toBe('');
    expect(worse(hand, at(0.15), at(0.2), around)).toBe('');
  });
});
describe('a walk from a strongly tilted body', () => {
  const { hand, around, angles } = all();
  const reach = (over: number, body: Body) => {
    let q: Angles = { ...angles, ...all().info.poses.reach_forward };
    for (let k = 0; k < 2000; k++) {
      const next = slide(hand, (n) => n, q, { r: 0, z: -0.002 }, 90 * DEG, { ...around, body }, DT);
      if (!next.q || lowest(hand, next.q, body) < over) break;
      q = next.q;
    }
    return q;
  };
  it('is barred where the hand would come to the floor when the body goes back toward level', () => {
    const back = { height: 0.125, roll: 0, pitch: -0.15 };
    // also with the hand higher than the page calls close to the floor
    for (const over of [0.006, 0.035]) expect(sinks(hand, reach(over, back), around, back, 0.0925)).toBe('The hand is at the floor'); // prettier-ignore
    expect(sinks(hand, { ...angles, ...all().info.poses.look_ahead }, around, back, 0.0925)).toBe('');
  });
  it('is free with the arm in every stored position, however the body stands', () => {
    for (const [name, pose] of Object.entries(all().info.poses))
      for (const height of [0.06, 0.0925, 0.125])
        for (const roll of [-0.15, 0, 0.15])
          for (const pitch of [-0.15, 0, 0.15])
            expect(sinks(hand, { ...angles, ...pose }, around, { height, roll, pitch }, 0.0925), `${name} ${height} ${roll} ${pitch}`).toBe(''); // prettier-ignore
  });
  it('is free from a body that a walk leaves as it is', () => {
    for (const pitch of [0, 0.1, -0.05]) {
      const body = { height: 0.11, roll: 0, pitch };
      expect(sinks(hand, reach(0.006, body), around, body, 0.0925)).toBe('');
    }
  });
});
describe('height and tilt', () => {
  it('follow from the angles of the legs, and are not known while a foot is up', () => {
    const { shape, info, angles, around } = all();
    const feet = [...place(shape, angles)].filter(([link]) => link.endsWith('_foot')).map(([, p]) => p.at[2]);
    expect(around.body.height).toBeCloseTo(-Math.min(...feet), 3);
    expect(Math.abs(around.body.roll) + Math.abs(around.body.pitch)).toBeLessThan(0.5 * DEG);
    const leg = info.legs[0]?.joints[1] ?? '';
    expect(standing(shape, info, { ...angles, [leg]: (angles[leg] ?? 0) + 0.3 })).toBeUndefined();
  });
  it('knows the knees from where the feet stand', () => {
    const { shape, angles, hand, around, info } = all();
    const places = place(shape, angles);
    hand.legs.forEach((leg, i) => {
      const lines = legLines(leg, around.feet[i] ?? [0, 0, 0], around.body, around.body);
      const lower = places.get(shape.joints.find((j) => j.name === info.legs[i]?.joints[2])?.child ?? '')?.at ?? [];
      lines[1]?.[1].forEach((v, k) => expect(v).toBeCloseTo(lower[k] ?? 9, 3));
    });
  });
});
