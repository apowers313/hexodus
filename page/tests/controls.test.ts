import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { LiveIn } from '../src/contract/live.in.ts';
import { chain, DEG, handOf, standing, touches } from '../src/robot/hand.ts';
import type { Live } from '../src/robot/live.ts';
import { poseNow } from '../src/robot/moves.ts';
import { readUrdf } from '../src/robot/shape.ts';
import { ACTS, Controls, digitOf, goPose, keysOf, type StickName, wayOf } from '../src/ui/controls.ts';
import { Block } from '../fake/block.ts';
import { Line, now, pass } from './line.ts';

type Sent = Extract<LiveIn, { t: 'wish' }>;
let line: Line;
let c: Controls;
let end: () => void;
beforeEach(async () => {
  vi.useFakeTimers();
  line = new Line();
  line.robot.standNow();
  line.robot.poseNow('look_ahead');
  c = new Controls({ live: line.live, info: line.robot.info, shape: readUrdf(line.robot.urdf) }, now);
  end = c.start();
  await pass(300);
  void line.live.take();
  await pass(300);
});
afterEach(() => {
  end();
  line.end();
  vi.useRealTimers();
});
const wishes = () => line.sent.filter((m): m is Sent => m.t === 'wish');
const at = (joint: string) => line.robot.commanded[line.robot.index(joint)] ?? NaN;
const last = () => wishes().at(-1);
const moves = (w: Sent | undefined) => !!w && !!(w.velocity?.some(Boolean) || w.pose || w.joints);
const rests = async () => {
  await pass(2000);
  expect(moves(last())).toBe(false);
  expect(line.live.view.motion).toBeNull();
};
const note = () => line.live.view.note?.text;
const tip = () => {
  const { info } = line.robot;
  const hand = handOf(info, readUrdf(line.robot.urdf));
  if (!hand) throw new Error('no arm');
  return chain(hand, Object.fromEntries(info.joints.map((j) => [j.name, at(j.name)])));
};

describe('the way that is shown', () => {
  const way = () => line.live.view.motion?.way;
  const [x, turn] = [0.15, 0.5];
  it('is what the wish says, for three seconds, and none when nothing walks', async () => {
    c.choose({ speed: 'Fast' });
    c.press('walk-forward', 'key');
    await pass(400);
    expect(way()).toEqual([x, 0, 0, 3]);
    c.press('walk-turn-left', 'key');
    await pass(400);
    expect(way()?.[0]).toBeCloseTo(x / Math.SQRT2, 9); // both at once are too much: slower, on the same circle
    expect(way()?.[2]).toBeCloseTo(turn / Math.SQRT2, 9);
    c.letGo('walk-forward', 'key');
    c.letGo('walk-turn-left', 'key');
    await rests();
    c.press('body-up', 'key');
    await pass(400);
    expect(way()).toBeUndefined();
  });
  it('of a click is one step, and gets shorter as that is done', async () => {
    c.choose({ speed: 'Fast' });
    c.press('walk-forward', 'key');
    await pass(100);
    c.letGo('walk-forward', 'key');
    const first = way();
    expect(first?.slice(0, 3)).toEqual(wayOf(line.robot.info, 'walk-forward', 1).slice(0, 3));
    expect(first?.[3]).toBeLessThanOrEqual(wayOf(line.robot.info, 'walk-forward', 1)[3]);
    await pass(200);
    expect(way()?.[3]).toBeLessThan(first?.[3] ?? 0);
  });
  it('of a run of steps ends with it', async () => {
    c.choose({ steps: 3 });
    expect(wayOf(line.robot.info, 'walk-back', 3)).toEqual([-x / 2, 0, 0, 3]);
    c.press('walk-back', 'button', 3);
    await pass(60);
    c.letGo('walk-back', 'button');
    await pass(2000);
    expect(way()?.[3]).toBeGreaterThan(0.5);
    expect(way()?.[3]).toBeLessThan(1.5);
  });
});

describe('a press', () => {
  it('moves its own part a little when it is short, whatever the control, and then all rests', async () => {
    for (const [id, act] of Object.entries(ACTS).filter(([name]) => name !== 'take-hold')) {
      line.sent = [];
      expect(c.press(id, 'key'), id).toBe(true);
      await pass(80);
      c.letGo(id, 'key');
      await rests();
      const asked = wishes().filter(moves);
      expect(asked.length, id).toBeGreaterThanOrEqual(id.startsWith('walk') ? 11 : 3);
      expect(asked.length, id).toBeLessThanOrEqual(id.startsWith('walk') ? 14 : 6);
      const part = id.startsWith('walk') ? 'velocity' : id.startsWith('body') ? 'pose' : 'joints';
      for (const w of asked) expect(Object.keys(w).filter((k) => ['velocity', 'pose', 'joints'].includes(k)), act.name).toEqual([part]); // prettier-ignore
    }
  });
  it('walks in the robot axes, at first slowly, then as chosen, and backward always slowly', async () => {
    const [x = 0, , turn = 0] = line.robot.info.max_speed ?? [];
    c.choose({ speed: 'Fast' });
    c.press('walk-forward', 'key');
    expect(last()?.velocity).toEqual([x / 2, 0, 0]);
    await pass(400);
    expect(last()?.velocity).toEqual([x, 0, 0]);
    c.letGo('walk-forward', 'key');
    await rests();
    c.press('walk-back', 'key');
    await pass(600);
    expect(last()?.velocity).toEqual([-x / 2, 0, 0]);
    c.letGo('walk-back', 'key');
    await rests();
    c.press('walk-turn-right', 'key');
    await pass(600);
    expect(last()?.velocity).toEqual([0, 0, -turn]);
  });
  it('sums what is held: walking, body and arm go in one message, and each ends on its own release', async () => {
    for (const id of ['walk-forward', 'body-up', 'arm-left']) c.press(id, 'key');
    await pass(400);
    expect(Object.keys(last() ?? {})).toEqual(expect.arrayContaining(['velocity', 'pose', 'joints']));
    c.letGo('walk-forward', 'key');
    await pass(400);
    expect(last()?.velocity).toBeUndefined();
    expect(last()?.joints).toBeDefined();
    c.letGo('arm-left', 'mouse'); // another finger's release
    await pass(300);
    expect(last()?.joints).toBeDefined();
    c.letGo('arm-left', 'key');
    c.letGo('body-up', 'key');
    await rests();
  });
  it('sends one wish each time, twenty a second, however much is held', async () => {
    c.press('walk-forward', 'key');
    c.press('arm-up', 'key');
    c.press('body-down', 'key');
    line.sent = [];
    await pass(1000);
    expect(wishes()).toHaveLength(20);
  });
});

describe('a run of steps', () => {
  const run = async () => {
    c.press('walk-forward', 'mouse', 3);
    await pass(80);
    c.letGo('walk-forward', 'mouse');
  };
  it('goes on by itself, counts, and ends', async () => {
    await run();
    expect(c.shown.run).toEqual({ step: 1, steps: 3 });
    await pass(1100);
    expect(c.shown.run).toEqual({ step: 2, steps: 3 });
    await pass(2000);
    await rests();
    expect(c.shown.run).toBeNull();
  });
  it('is not ended by a double click, and is by a later one', async () => {
    await run();
    await pass(150);
    expect(c.press('walk-forward', 'mouse', 3)).toBe(false);
    c.letGo('walk-forward', 'mouse');
    expect(c.shown.run).not.toBeNull();
    await pass(700);
    expect(c.press('walk-forward', 'mouse', 3)).toBe(false);
    expect(c.shown.run).toBeNull();
    expect(note()).toBe('Steps canceled');
    await rests();
  });
  it.each(['walk-left', 'arm-up', 'body-up'])('gives way to %s at once, which does its own', async (id) => {
    await run();
    await pass(100); // long before the time in which the same button counts as a double click
    expect(c.press(id, 'key')).toBe(true);
    expect(c.shown.run).toBeNull();
    expect(note()).toBe('Steps canceled');
    await pass(400);
    expect(last()?.velocity?.[0] ?? 0).toBe(0);
    expect(moves(last())).toBe(true);
    expect(c.shown.on).toEqual([id]);
  });
  it('begins anew with the next click after another control has ended it, however soon that is', async () => {
    await run();
    c.press('arm-left', 'key');
    await pass(80);
    c.letGo('arm-left', 'key');
    await run();
    expect(c.shown.run).toEqual({ step: 1, steps: 3 });
  });
  it('gives way to a stored position too', async () => {
    await run();
    await pass(100);
    c.go(goPose('carry'));
    await pass(200);
    expect(last()?.velocity).toBeUndefined();
    expect(last()?.joints).toBeDefined();
  });
});

describe('what goes by itself', () => {
  it('reaches every stored position with its key, and rests there', async () => {
    const { info } = line.robot;
    const keys = keysOf(info);
    for (const pose of [...Object.keys(info.poses), ...Object.keys(info.poses).reverse()]) {
      const id = keys.get(digitOf(info, pose)) ?? '';
      if (poseNow(info, line.live.view.state) === pose) continue;
      c.go(id);
      expect(c.shown.pose, note()).toBe(pose);
      await pass(12_000);
      expect(poseNow(info, line.live.view.state)).toBe(pose);
      await rests();
    }
  });
  it('comes to the position also when messages wait a moment and then arrive together, whenever that is', async () => {
    const { info } = line.robot;
    const arm = Object.entries(info.poses['straight_up'] ?? {});
    for (let after = 50; after < 2500; after += 50) {
      line.robot.poseNow('look_ahead');
      await pass(500);
      c.go(goPose('straight_up'));
      await pass(after);
      line.gap(300);
      await pass(6000);
      expect(note(), `after ${after} ms`).toBeUndefined(); // the page did not end it
      for (const [joint, to] of arm)
        expect(Math.abs(at(joint) - to), `${joint}, after ${after} ms`).toBeLessThan(DEG / 2);
    }
  });
  it('goes the rest of the way at the next press when it was paused just before the position', async () => {
    const arm = Object.entries(line.robot.info.poses['straight_up'] ?? {});
    const off = () => Math.max(...arm.map(([joint, to]) => Math.abs(at(joint) - to)));
    let close = 0;
    for (let after = 50; after < 2500; after += 50) {
      line.robot.poseNow('look_ahead');
      await pass(1000);
      c.go(goPose('straight_up'));
      await pass(after);
      line.stall(900); // the browser does nothing for so long
      await pass(3000);
      if (off() > DEG / 2 && off() < 3 * DEG) close++;
      c.go(goPose('straight_up'));
      await pass(6000);
      expect(off(), `after ${after} ms`).toBeLessThan(DEG / 2);
    }
    expect(close).toBeGreaterThan(0); // it was paused there
  });
  it('is canceled by the same press later, and not by a double click', async () => {
    c.go(goPose('straight_up'));
    await pass(200);
    c.go(goPose('straight_up'));
    expect(c.shown.pose).toBe('straight_up');
    await pass(500);
    c.go(goPose('straight_up'));
    expect(c.shown.pose).toBe('');
    expect(note()).toBe('Canceled');
    await rests();
  });
  it('stays canceled when the click on Cancel was a double one, and so does a run of steps', async () => {
    c.go(goPose('straight_up'));
    await pass(1000);
    c.go(goPose('straight_up'));
    await pass(150);
    c.go(goPose('straight_up'));
    expect(c.shown.on).toEqual([]);
    await rests();
    c.go(goPose('straight_up'));
    expect(c.shown.pose).toBe('straight_up'); // later it is a new press
    await pass(12_000);
    c.press('walk-forward', 'mouse', 10);
    c.letGo('walk-forward', 'mouse');
    await pass(1000);
    for (let k = 0; k < 2; k++) {
      c.press('walk-forward', 'mouse', 10);
      c.letGo('walk-forward', 'mouse');
      await pass(150);
    }
    expect(c.shown.on).toEqual([]);
    c.press('walk-forward', 'mouse', 1);
    c.letGo('walk-forward', 'mouse');
    await pass(3000);
    c.press('walk-forward', 'mouse', 10);
    c.letGo('walk-forward', 'mouse');
    await pass(1000);
    c.cancelRun();
    await pass(150);
    c.choose({ steps: 10 }); // the second click of the mouse falls on what comes in the place of Cancel
    expect(c.shown.steps).toBe(1);
    await rests();
  });
  it('stops short when the body goes down under the hand on its way', async () => {
    c.press('body-up', 'key');
    await pass(4000);
    c.letGo('body-up', 'key');
    await rests();
    c.go(goPose('reach_forward'));
    await pass(8000);
    c.press('arm-down', 'key');
    await pass(20_000);
    c.letGo('arm-down', 'key');
    await rests();
    const { info } = line.robot;
    const low = Object.fromEntries(info.joints.filter((j) => j.direct && !j.opening).map((j) => [j.name, at(j.name)]));
    c.go(goPose('look_ahead'));
    await pass(9000);
    info.poses['low'] = low; // clear of the floor only as long as the body is high
    c.go(goPose('low'));
    expect(c.shown.pose).toBe('low');
    c.press('body-down', 'key');
    await pass(9000);
    c.letGo('body-down', 'key');
    await rests();
    const { body } = standing(readUrdf(line.robot.urdf), info, Object.fromEntries(info.joints.map((j) => [j.name, at(j.name)]))) ?? {}; // prettier-ignore
    expect(body?.height).toBeLessThan(0.09);
    expect((body?.height ?? 0) + tip().tip.z).toBeGreaterThan(0);
  });
  it('waits until the feet have stood once, because before that nobody knows what is in the way', async () => {
    const early = new Controls({ live: line.live, info: line.robot.info, shape: readUrdf(line.robot.urdf) }, now); // prettier-ignore
    for (const press of [() => early.go(goPose('reach_forward')), () => void early.press('arm-down', 'key'), () => void early.press('body-up', 'key')]) {
      line.live.note('');
      press();
      expect(line.live.view.motion).toBeNull();
      expect(note()).toBe('Let the robot stand still first');
    }
    expect(early.press('walk-forward', 'key')).toBe(true);
    early.letGoAll();
    await pass(1000);
  }); // prettier-ignore
  it('opens and closes the gripper', async () => {
    const [closed = 0, open = 0] = line.robot.info.joints.find((j) => j.opening)?.opening ?? [];
    c.go('grip-open');
    await pass(4000);
    expect(at('gripper')).toBeCloseTo(open, 2);
    c.go('grip-open');
    expect(note()).toBe('The gripper is open');
    c.go('grip-close');
    await pass(4000);
    expect(at('gripper')).toBeCloseTo(closed, 2);
    await rests();
  });
  it.each(['grip-open', 'body-level', goPose('reach_forward')])(
    'does not give %s up while the robot is still on its way, however slowly its time goes',
    async (id) => {
      const open = line.robot.info.joints.find((j) => j.opening)?.opening?.[1] ?? NaN;
      c.press('body-forward', 'key');
      await pass(900);
      c.letGo('body-forward', 'key');
      await rests();
      line.robot.dt /= 40; // as that of a simulated robot on a busy computer
      c.go(id);
      for (let i = 0; i < 400 && c.shown.on.includes(id); i++) await pass(1000);
      if (id === 'grip-open') expect(Math.abs(at('gripper') - open)).toBeLessThan(0.01);
      else if (id === 'body-level') expect(Math.abs(c.standsNow()?.pitch ?? 9)).toBeLessThan(0.5 * DEG);
      else expect(poseNow(line.robot.info, line.live.view.state)).toBe('reach_forward');
      expect(c.shown.on).toEqual([]);
    },
  );
  it('gives the gripper up when it does not get there', async () => {
    for (const joint of line.robot.info.joints) if (joint.opening) joint.speed = 0;
    c.go('grip-open');
    await pass(1000);
    expect(c.shown.on).toContain('grip-open');
    await pass(4000);
    expect(c.shown.on).toEqual([]);
    await rests();
  });
  it('opens the gripper on the way to a position that points at the floor, and a cancel ends both', async () => {
    const open = line.robot.info.joints.find((j) => j.opening)?.opening?.[1] ?? NaN;
    const shut = at('gripper');
    expect(shut).not.toBeCloseTo(open, 2);
    c.go(goPose('look_down'));
    expect(c.shown.on).not.toContain('grip-open');
    await pass(12_000);
    c.go(goPose('reach_down'));
    expect(c.shown.on).toContain('grip-open');
    await pass(700);
    c.go(goPose('reach_down'));
    expect(c.shown.on).toEqual([]);
    await pass(1000);
    c.go(goPose('reach_down'));
    await pass(12_000);
    expect(poseNow(line.robot.info, line.live.view.state)).toBe('reach_down');
    expect(at('gripper')).toBeCloseTo(open, 2);
    expect((Math.abs(tip().f) * 180) / Math.PI).toBeGreaterThan(175);
  });
  it('makes the body level', async () => {
    c.press('body-forward', 'key');
    await pass(900);
    c.letGo('body-forward', 'key');
    await rests();
    expect(c.bodyNow()?.pitch).toBeGreaterThan(5 * DEG);
    c.go('body-level');
    await pass(2000);
    expect(Math.abs(c.bodyNow()?.pitch ?? 9)).toBeLessThan(0.5 * DEG);
    await rests();
    expect(c.why('body-level')).toBe('The body is level');
  });
  it('leaves the body tilted when the hand is in the way, says so, and does not go on once the hand is up', async () => {
    c.press('body-back', 'key');
    await pass(900);
    c.letGo('body-back', 'key');
    c.go(goPose('reach_forward'));
    await pass(8000);
    c.press('arm-down', 'key');
    await pass(20_000);
    c.letGo('arm-down', 'key');
    await rests();
    c.go('body-level');
    await pass(400);
    expect(c.shown.limit).toMatch(/Raise the hand first\.$/);
    expect(c.shown.on).toEqual([]);
    await rests();
    const { pitch = 0 } = c.bodyNow() ?? {};
    c.press('arm-up', 'key');
    await pass(2000);
    c.letGo('arm-up', 'key');
    await rests();
    expect(c.bodyNow()?.pitch).toBeCloseTo(pitch, 2);
    expect(Math.abs(pitch)).toBeGreaterThan(3 * DEG);
  });
});

describe('height and tilt', () => {
  it('begin where the robot is, stay in the limits, and dim the button there', async () => {
    const start = c.bodyNow()?.height ?? 0;
    c.press('body-up', 'key');
    expect(last()?.pose?.height).toBeCloseTo(start + 0.025 * 0.05, 4);
    await pass(4000);
    expect(c.shown.on).toEqual([]);
    expect(c.atEnd('body-up')).toBe('The body is at its highest');
    const top = line.robot.info.pose_limits.height?.[1] ?? 0;
    expect(Math.max(...wishes().map((w) => w.pose?.height ?? 0))).toBeLessThanOrEqual(top);
  });
  it('tilts from the front over level to the back, and says at each end why it goes no farther', async () => {
    for (const [id, way, end] of [['body-forward', 1, 'forward'], ['body-back', -1, 'back'], ['body-left', -1, 'left'], ['body-right', 1, 'right']] as const) {
      c.press(id, 'key');
      while (c.shown.on.length) await pass(50);
      expect(c.shown.limit).toBe(`The body tilts ${end} 9 deg at most`);
      expect(c.shown.on).toEqual([]);
      c.letGo(id, 'key');
      await rests();
      expect(c.standsNow()?.[ACTS[id]?.axis as 'pitch' | 'roll']).toBeCloseTo(way * 0.15, 2);
      c.press(id, 'key');
      expect(note()).toBe(`The body tilts ${end} 9 deg at most`);
    }
  }); // prettier-ignore
  it('counts as at its end where the servos end up a hair before it', () => {
    const { height = 0 } = c.bodyNow() ?? {};
    line.robot.info.pose_limits.height = [height - 0.0015, 1];
    expect(c.atEnd('body-down')).toBe('The body is at its lowest');
    line.robot.info.pose_limits.height = [height - 0.003, 1];
    expect(c.atEnd('body-down')).toBe('');
  });
  it('go on from the last height while it walks', async () => {
    const start = c.bodyNow()?.height ?? 0;
    c.press('walk-forward', 'key');
    await pass(1000);
    for (let i = 0; i < 2; i++) {
      c.press('body-down', 'key');
      await pass(500);
      c.letGo('body-down', 'key');
      await pass(500);
    }
    expect(c.bodyNow()?.height).toBeLessThan(start - 0.02);
    expect(c.bodyNow()?.height).toBeGreaterThan(start - 0.03);
  });
});

describe('the hand', () => {
  it('goes out, in, up and down in its own plane', async () => {
    for (const [id, key, way] of [['arm-up', 'z', 1], ['arm-out', 'r', 1], ['arm-in', 'r', -1], ['arm-down', 'z', -1]] as const) {
      const before = tip();
      c.press(id, 'key');
      await pass(600);
      c.letGo(id, 'key');
      await rests();
      expect((tip().tip[key] - before.tip[key]) * way, id).toBeGreaterThan(0.01);
      expect(Math.abs(tip().f - before.f), id).toBeLessThan(15 * DEG); // as its arc has it
    }
  }); // prettier-ignore
  it('goes sideways no faster than out and in, however far out it is', async () => {
    c.go(goPose('reach_forward'));
    await pass(12_000);
    const [yaw, r] = [at('limb_yaw'), tip().tip.r];
    c.press('arm-left', 'key');
    await pass(1000);
    const way = (at('limb_yaw') - yaw) * r;
    expect(way).toBeGreaterThan(0.025);
    expect(way).toBeLessThan(0.042); // 40 mm a second at Slow
  });
  it('stops at the floor and says so, and then the robot walks slowly', async () => {
    c.go(goPose('reach_forward'));
    await pass(8000);
    c.press('arm-down', 'key');
    await pass(18_000);
    expect(c.shown.limit).toBe('The hand is at the floor');
    c.letGo('arm-down', 'key');
    await rests();
    c.choose({ speed: 'Fast' });
    c.press('walk-forward', 'key');
    await pass(800);
    expect(last()?.velocity?.[0]).toBeCloseTo((line.robot.info.max_speed?.[0] ?? 0) / 2);
    expect(c.shown.limit).toBe('Hand near the floor: walking slowly');
    c.press('arm-up', 'key');
    await pass(2500);
    expect(last()?.velocity?.[0]).toBeCloseTo(line.robot.info.max_speed?.[0] ?? 0);
  });
  it('does not walk where that would bring the hand to the floor, for a walk gives up a part of a strong tilt', async () => {
    c.go(goPose('reach_forward'));
    await pass(8000);
    for (const id of ['body-up', 'body-back']) {
      c.press(id, 'key');
      await pass(5000);
      c.letGo(id, 'key');
      await rests();
    }
    c.press('arm-down', 'key');
    await pass(25_000);
    c.letGo('arm-down', 'key');
    await rests();
    line.sent = [];
    c.press('walk-forward', 'key');
    await pass(1500);
    expect(c.shown.limit).toBe('Walking levels the body a little. Raise the hand first.');
    expect(wishes().some((w) => w.velocity?.some(Boolean))).toBe(false);
    c.press('arm-up', 'key');
    await pass(4000);
    expect(last()?.velocity?.[0]).toBeGreaterThan(0);
    c.letGo('arm-up', 'key');
    c.letGo('walk-forward', 'key');
    await rests();
  });
  it('swings over a leg and not into it', async () => {
    c.go(goPose('reach_forward'));
    await pass(8000);
    c.press('arm-down', 'key');
    await pass(20_000);
    c.letGo('arm-down', 'key');
    await rests();
    const low = tip().tip.z;
    c.press('arm-left', 'key');
    await pass(8000);
    expect(c.shown.limit).toBe('');
    expect(at('limb_yaw')).toBeGreaterThan(0.6);
    expect(tip().tip.z).toBeGreaterThan(low + 0.05);
    c.letGo('arm-left', 'key');
    await rests();
  });
  it('never runs ahead of an arm that the robot holds still', async () => {
    const yaw = line.robot.index('limb_yaw');
    const tick = line.robot.tick.bind(line.robot);
    line.robot.tick = () => {
      tick();
      line.robot.commanded[yaw] = line.robot.measured[yaw] = 0;
    };
    c.choose({ speed: 'Slow' });
    c.press('arm-left', 'key');
    await pass(1500);
    expect(c.shown.limit).toBe(''); // no foot moves
    c.press('walk-turn-left', 'key');
    await pass(600);
    expect(c.shown.limit).toBe('The arm waits until the feet are down');
    c.letGo('walk-turn-left', 'key');
    expect(Math.max(...wishes().map((w) => w.joints?.limb_yaw ?? 0))).toBeLessThan(8 * DEG);
    expect(wishes().findLast((w) => w.joints)?.joints?.limb_yaw).toBeLessThan(1 * DEG);
    line.robot.tick = tick;
    await pass(1500);
    expect(at('limb_yaw')).toBeGreaterThan(8 * DEG);
  });
  const HELD = { turn: 'arm-left', out: 'arm-out', height: 'arm-up', wrist: 'arm-roll-left' };
  const ways: [string, () => unknown][] = [
    ...Object.entries(HELD).map(([name, id]): [string, () => unknown] => [name, () => c.press(id, 'key')]),
    [
      'a joystick',
      () => {
        c.hold('reach', 'pointer 1');
        c.push('reach', 'pointer 1', 1, 1);
      },
    ],
    [
      'a stored position',
      () => {
        c.go(goPose('straight_up'));
      },
    ],
  ];
  it.each(ways)('goes on no faster after a walk, for which the robot held it a moment: %s', async (_name, begin) => {
    const arm = line.robot.info.joints.flatMap((j, i) => (j.direct && !j.opening ? [i] : []));
    const angles = () => arm.map((i) => line.robot.commanded[i] ?? NaN);
    const fastest = async (ms: number) => {
      let most = 0;
      for (let t = 0; t < ms; t += 100) {
        const before = angles();
        await pass(100);
        most = Math.max(most, ...angles().map((v, k) => Math.abs(v - (before[k] ?? NaN))));
      }
      return most;
    };
    c.press('walk-forward', 'key');
    await pass(300);
    begin();
    const usual = await fastest(700);
    c.letGo('walk-forward', 'key');
    // as the walking program does until the feet are down
    const tick = line.robot.tick.bind(line.robot);
    const held = angles();
    line.robot.tick = () => {
      tick();
      arm.forEach((i, k) => (line.robot.commanded[i] = held[k] ?? null));
    };
    vi.setSystemTime(now() + 100); // the browser has other work, and this page's turn comes late
    await pass(300);
    line.robot.tick = tick;
    expect(usual).toBeGreaterThan(0);
    expect(await fastest(600)).toBeLessThan(1.5 * usual);
  });
  it('follows the pointer, and stays when it is let go', async () => {
    const from = tip().tip;
    c.dragTo({ what: 'hand', r: from.r + 0.02, z: from.z + 0.03 }, 'pointer 1');
    await pass(2000);
    expect(tip().tip.r).toBeCloseTo(from.r + 0.02, 2);
    expect(tip().tip.z).toBeCloseTo(from.z + 0.03, 2);
    c.lift('pointer 1');
    await rests();
  });
  it('points as it was asked to again, also when it was let go on the way', async () => {
    c.go(goPose('reach_down'));
    await pass(8000);
    const from = tip();
    for (const out of [0.1, 0]) {
      c.dragTo({ what: 'hand', r: from.tip.r + out, z: from.tip.z }, 'pointer 1');
      await pass(3000);
      if (out) expect(from.f - tip().f).toBeGreaterThan(15 * DEG);
      c.lift('pointer 1');
      await rests();
      await pass(1000);
    }
    expect(Math.abs(tip().f - from.f)).toBeLessThan(4 * DEG);
  });
  it('goes on at once from a pointer that rested, and says nothing of feet', async () => {
    const from = tip().tip;
    c.dragTo({ what: 'hand', r: from.r, z: from.z }, 'pointer 1');
    await pass(2000);
    const sent = wishes().length;
    c.dragTo({ what: 'hand', r: from.r + 0.03, z: from.z });
    for (let k = 0; k < 10; k++) {
      await pass(50);
      expect(c.shown.limit).toBe('');
    }
    expect(wishes().length).toBeGreaterThan(sent);
    expect(tip().tip.r - from.r).toBeGreaterThan(0.015);
    c.lift('pointer 1');
    await rests();
  });
  it('turns to the pointer as well, no faster than the hand goes straight', async () => {
    const { r, z } = tip().tip;
    c.dragTo({ what: 'hand', r, z, turn: 0.5 }, 'pointer 1');
    await pass(1000);
    expect(at('limb_yaw') * r).toBeGreaterThan(0.05);
    expect(at('limb_yaw') * r).toBeLessThan(0.13);
    await pass(3000);
    expect(at('limb_yaw')).toBeCloseTo(0.5, 2);
    expect(tip().tip.r).toBeCloseTo(r, 2);
    c.lift('pointer 1');
    await rests();
  });
});

describe('everything ends', () => {
  const all = () => {
    c.press('walk-forward', 'key');
    c.press('arm-up', 'key');
    c.go('grip-open');
  };
  it.each<[string, () => unknown]>([
    ['the window is left', () => { c.letGoAll('Let go'); }],
    ['STOP', () => { line.live.stop(); }],
    ['the page is hidden', () => { line.live.setVisible(false); }],
    ['the connection is lost', () => { line.cut(); }],
    ['another one takes control', () => { line.robot.button(); }],
    ['the connection is slow', () => { line.delay = 700; }],
  ])('when %s', async (_, happens) => {
    all();
    await pass(300);
    expect(c.shown.on).toHaveLength(3);
    happens();
    await pass(1500);
    line.sent = [];
    line.delay = 0;
    await pass(4000);
    expect(c.shown.on).toEqual([]);
    expect(wishes().filter(moves)).toEqual([]);
  }); // prettier-ignore
  it('when the robot refuses, with a sentence', async () => {
    c.press('arm-up', 'key');
    line.robot.info = { ...line.robot.info, joints: line.robot.info.joints.map((j) => ({ ...j, limits: [9, 9] as [number, number] })) };
    await pass(300);
    expect(note()).toBe('refused: outside_limits');
    expect(c.shown.on).toEqual([]);
  }); // prettier-ignore
  it('that began with a fresh picture, when the picture stops; and then a press is one step', async () => {
    c.press('walk-forward', 'key');
    c.press('arm-up', 'key');
    await pass(300);
    c.see(false, true);
    await pass(100);
    expect(c.shown.on).toEqual(['arm-up']);
    expect(note()).toBe('Video paused: one step at a time');
    line.sent = [];
    c.press('walk-forward', 'key');
    await pass(3000);
    const walked = wishes().filter((w) => w.velocity?.some(Boolean));
    expect(walked.length).toBeGreaterThan(8);
    expect(walked.length).toBeLessThan(15);
  });
  it('that the mouse steers, when picture or scan stops', async () => {
    for (const what of ['seeing', 'scanning'] as const) {
      c.steer([1, 0, 0], 'pointer 1');
      await pass(300);
      expect(last()?.velocity?.[0]).toBeGreaterThan(0);
      c.see(what !== 'seeing', what !== 'scanning');
      await rests();
      expect(c.isSteering).toBe(false);
      c.see(true, true);
    }
  });
});

describe('one finger, one control', () => {
  const velocity = () => last()?.velocity;
  it('two hold two controls, and lifting one leaves the other', async () => {
    c.press('walk-forward', 'pointer 1');
    c.press('body-up', 'pointer 2');
    await pass(400);
    expect(velocity()?.[0]).toBeGreaterThan(0);
    expect(last()?.pose).toBeDefined();
    c.letGo('walk-forward', 'pointer 2'); // not its own
    c.letGo('walk-forward', 'pointer 1');
    await pass(400);
    expect(c.shown.on).toEqual(['body-up']);
    expect(last()?.pose).toBeDefined();
    c.letGo('body-up', 'pointer 2');
    await rests();
  });
  it('one steers and another leads the body: each ends with its own, and nobody takes it over', async () => {
    c.steer([1, 0, 0], 'pointer 1');
    c.dragTo({ what: 'body', to: { height: 0.09 } }, 'pointer 2');
    expect(c.steer([-1, 0, 0], 'pointer 3')).toBe(false);
    expect(c.dragTo({ what: 'body', to: { height: 0.05 } }, 'pointer 3')).toBe(false);
    await pass(300);
    expect(velocity()?.[0]).toBeGreaterThan(0);
    c.lift('pointer 3');
    expect(c.isSteering).toBe(true);
    c.lift('pointer 1');
    expect(c.isSteering).toBe(false);
    expect(c.shown.dragging).toBe('body');
    c.lift('pointer 2');
    await rests();
  });
  it.each<[string, () => unknown, () => unknown]>([
    ['a stop that is cleared', () => { line.live.stop(); }, () => line.live.clearStop(false)],
    ['a stop at the robot that is cleared', () => { line.robot.button(); }, () => line.live.clearStop(false)],
    ['a lost connection that is back', () => { line.cut(); }, () => line.live.take()],
    ['control given away and taken back', () => line.live.release(), () => line.live.take()],
  ])('what is held through %s moves nothing until it is pressed anew', async (_, away, back) => {
    const lifted: (string | undefined)[] = [];
    c.onLetGo((from) => lifted.push(from));
    c.press('walk-forward', 'pointer 1');
    c.press('arm-up', 'key KeyY');
    c.steer([1, 0, 0], 'pointer 2');
    c.setShift(true);
    await pass(300);
    away();
    await pass(2500);
    expect(lifted).toContain(undefined); // whatever is held besides has been told
    expect(c.shown).toMatchObject({ on: [], speed: 'Slow' });
    line.sent = [];
    void back();
    await pass(3000);
    // what the fingers that are still down go on to say
    expect(c.steer([1, 0, 0])).toBe(false);
    c.letGo('walk-forward', 'pointer 1');
    await pass(1000);
    expect(line.live.view.state?.status).toBe('ready');
    expect(wishes().filter(moves)).toEqual([]);
    expect(c.press('walk-forward', 'pointer 1')).toBe(true);
    await pass(300);
    expect(velocity()?.[0]).toBeGreaterThan(0);
  }); // prettier-ignore
  it('lets go of what is held when the robot cannot move any more, though no motion was on', async () => {
    let told = 0;
    c.onLetGo(() => told++);
    await pass(500);
    expect(told).toBe(0);
    line.robot.button();
    await pass(1500);
    expect(told).toBe(1);
  });
});

describe('a stop with something in the jaws', () => {
  it('is cleared and the gripper opened by one action, which moves nothing else', async () => {
    c.go('grip-close');
    await pass(500);
    line.robot.gripped = true;
    line.live.stop();
    await pass(1500);
    expect(c.freesHand()).toBe(true);
    const arm = at('limb_shoulder');
    line.sent = [];
    c.go('grip-open');
    await pass(200);
    line.robot.gripped = false;
    await pass(4000);
    expect(at('gripper')).toBeCloseTo(line.robot.info.joints.find((j) => j.opening)?.opening?.[1] ?? 9, 2);
    expect(at('limb_shoulder')).toBe(arm);
    for (const w of wishes().filter(moves)) expect(Object.keys(w.joints ?? {})).toEqual(['gripper']);
  });
  it.each([0, 60, 100, 140])(
    'stays closed when Stop is pressed again %i ms later, also after that is cleared',
    async (ms) => {
      line.robot.gripped = true;
      line.delay = 40;
      line.live.stop();
      await pass(1500);
      c.go('grip-open');
      await pass(ms);
      line.live.stop();
      line.sent = [];
      await pass(3000);
      void line.live.clearStop(false);
      await pass(3000);
      expect(line.live.view.state?.status).toBe('ready');
      expect(wishes().filter(moves)).toEqual([]);
    },
  );
  it('stays stopped when N was meant for the time before the stop', async () => {
    c.go('grip-close');
    await pass(300);
    line.robot.gripped = true;
    line.robot.button(); // somebody at the robot stops it
    for (let i = 0; i < 100 && line.live.view.state?.status !== 'stopped'; i++) await pass(10);
    await pass(200);
    c.go('grip-open');
    await pass(2000);
    expect(line.live.view.state?.status).toBe('stopped');
    c.go('grip-open');
    await pass(1000);
    expect(line.live.view.state?.status).not.toBe('stopped');
  });
  it('stays closed when this window was left before the stop was cleared', async () => {
    line.robot.gripped = true;
    line.live.stop();
    await pass(1500);
    line.delay = 40;
    c.go('grip-open');
    await pass(20);
    c.letGoAll();
    await pass(3000);
    expect(line.live.view.state?.status).toBe('ready');
    expect(wishes().filter(moves)).toEqual([]);
  });
  it('is offered after closing on nothing yet, and not without either', async () => {
    c.go('grip-close');
    await pass(100);
    line.live.stop();
    await pass(1500);
    expect(c.freesHand()).toBe(true);
    void line.live.clearStop(false);
    await pass(500);
    line.live.stop();
    await pass(1500);
    expect(c.freesHand()).toBe(false);
  });
});

describe('a stop while the held button closes the gripper', () => {
  const stops = async () => {
    line.live.stop();
    await pass(1500);
    return c.freesHand();
  };
  it.each<[string, () => unknown]>([
    ['with a key', () => undefined],
    ['with a second finger, which ends the hold first', () => c.gripTo(0.6)],
  ])('offers to open it, before the robot says that it holds: %s', async (_, first) => {
    c.gripTo(1);
    await pass(3000);
    c.gripTo(0);
    await pass(400);
    expect(line.live.view.state?.gripped).toBe(false);
    first();
    expect(await stops()).toBe(true);
  });
  it('does not when it was opening', async () => {
    c.gripTo(0);
    await pass(3000);
    c.gripTo(1);
    await pass(400);
    expect(await stops()).toBe(false);
  });
});

describe('something moves', () => {
  it('while a control is on, while the robot says so, and for a second after; not when it is stopped', async () => {
    await pass(2000);
    expect(c.moving()).toBe(false);
    c.press('walk-forward', 'key');
    expect(c.moving()).toBe(true);
    c.letGo('walk-forward', 'key');
    await pass(3000);
    expect(c.moving()).toBe(false);
    void line.live.lieDown();
    await pass(500);
    expect(c.moving()).toBe(true);
    line.live.stop();
    await pass(1500);
    expect(c.moving()).toBe(false);
    line.cut();
    expect(c.moving()).toBe(true);
  });
  it('while something goes by itself: a stored position, the gripper, also while its stop is cleared, and steps', async () => {
    await pass(2000);
    c.go('go-straight_up');
    await pass(300);
    expect(c.moving()).toBe(true);
    await pass(9000);
    expect(c.moving()).toBe(false);
    c.go('grip-open');
    await pass(300);
    expect(c.moving()).toBe(true);
    await pass(9000);
    c.press('walk-forward', 'pointer 1', 3);
    await pass(60);
    c.letGo('walk-forward', 'pointer 1');
    await pass(2000);
    expect(c.moving()).toBe(true);
    await pass(5000);
    expect(c.moving()).toBe(false);
    line.robot.gripped = true;
    line.live.stop();
    await pass(1500);
    line.delay = 100;
    expect(c.moving()).toBe(false);
    c.go('grip-open');
    await pass(50);
    expect(line.live.view.state?.status).toBe('stopped');
    expect(c.moving()).toBe(true);
  });
  it('or may at any moment, because somebody else is in control while the robot pauses', async () => {
    await pass(2000);
    const asSeen = (holder: { client: number; kind: 'program'; name: string }, status: 'ready' | 'stopped') => {
      const { view } = line.live;
      if (!view.state) throw new Error('no state');
      const live = Object.create(line.live, {
        view: { value: { ...view, state: { ...view.state, holder, status } } },
      }) as Live;
      return new Controls({ live, info: line.robot.info, shape: undefined }, () => now() + 60_000).moving();
    };
    const program = { client: 99, kind: 'program', name: 'patrol' } as const;
    expect(asSeen(program, 'ready')).toBe(true);
    expect(asSeen(program, 'stopped')).toBe(false);
    expect(asSeen({ ...program, client: line.live.view.hello?.client ?? 0 }, 'ready')).toBe(false);
  });
  it('is not denied before the robot has told how it is', () => {
    const live = Object.create(line.live, { view: { value: { ...line.live.view, state: undefined } } }) as Live;
    const early = new Controls({ live, info: line.robot.info, shape: undefined }, now);
    expect(early.moving()).toBe(true);
  });
});

describe('joysticks', () => {
  const push = async (...pushes: [stick: StickName, x: number, y: number][]) => {
    for (const [stick, right, up] of pushes) c.push(stick, `finger ${stick}`, right, up);
    await pass(100);
  };
  const touch = (...sticks: StickName[]) => {
    for (const stick of sticks) expect(c.hold(stick, `finger ${stick}`), note()).toBe(true);
  };
  const top = () => line.robot.info.max_speed ?? [0, 0, 0];

  it('move nothing by a touch, walk as fast as they are pushed, and end with the finger', async () => {
    touch('walk');
    await pass(500);
    expect(moves(last())).toBe(false);
    expect(line.live.view.motion).toBeNull();
    await push(['walk', 0, 0.4]); // the gentle start of every walk
    expect(last()?.velocity?.[0]).toBeCloseTo(0.2 * top()[0], 9);
    await pass(300);
    expect(last()?.velocity?.[0]).toBeCloseTo(0.4 * top()[0], 9);
    expect(line.live.view.motion?.doing).toBe('Walking forward');
    await push(['walk', -0.5, 0]);
    expect(last()?.velocity).toEqual([0, 0.5 * top()[1], 0]);
    expect(line.live.view.motion?.doing).toBe('Stepping left');
    await push(['walk', 0, 0]);
    await rests();
    expect(c.shown.thumbs).toEqual(['walk']);
    await push(['walk', 0, 1]);
    await pass(300);
    // all that the robot can do, although the speed of the keys is Slow
    expect(c.shown.chosen).toBe('Slow');
    expect(last()?.velocity?.[0]).toBeCloseTo(top()[0], 9);
    c.lift('finger walk');
    await rests();
    expect(c.shown.thumbs).toEqual([]);
  });
  it('are four at once: walking, height, camera and shoulder, and each ends on its own', async () => {
    touch('walk', 'turn', 'reach', 'lift');
    const was = [at('limb_wrist'), at('limb_shoulder')] as const;
    await push(['walk', 0, 1], ['turn', 0, 1], ['reach', 0, 1], ['lift', 0, 1]);
    await pass(400);
    expect(Object.keys(last() ?? {})).toEqual(expect.arrayContaining(['velocity', 'pose', 'joints']));
    expect(Math.abs(at('limb_wrist') - was[0])).toBeGreaterThan(0.05);
    expect(Math.abs(at('limb_shoulder') - was[1])).toBeGreaterThan(0.05);
    c.lift('finger reach');
    c.lift('finger lift');
    await pass(300);
    expect(last()?.joints).toBeUndefined();
    expect(last()?.velocity?.[0]).toBeGreaterThan(0);
    c.lift('finger walk');
    c.lift('finger turn');
    await rests();
  });
  it('raise the body at the speed they are pushed', async () => {
    const rise = async (by: number) => {
      const from = c.bodyNow()?.height ?? NaN;
      touch('turn');
      await push(['turn', 0, by]);
      await pass(300);
      c.lift('finger turn');
      const to = c.bodyNow()?.height ?? NaN;
      await rests();
      return to - from;
    };
    const slow = await rise(0.25);
    expect(slow).toBeGreaterThan(0);
    expect((await rise(1)) / slow).toBeCloseTo(4, 0);
  });
  it('add to the keys, and both together are no faster than the robot walks', async () => {
    touch('walk', 'turn');
    c.press('walk-forward', 'key w');
    await pass(400);
    expect(last()?.velocity?.[0]).toBeCloseTo(top()[0] / 2, 9);
    await push(['walk', 0, 0.25], ['turn', 0.5, 0]);
    expect(last()?.velocity?.[0]).toBeCloseTo(0.75 * top()[0], 9);
    expect(last()?.velocity?.[2]).toBeCloseTo(-top()[2] / 2, 9);
    await push(['walk', 0, 1]);
    expect(last()?.velocity?.[0]).toBeCloseTo(top()[0], 9);
  });
  it('belong to the finger that began, and a finger that stays through a stop does nothing until it is set down anew', async () => {
    touch('walk', 'reach');
    expect(c.hold('walk', 'another finger')).toBe(false);
    c.push('walk', 'another finger', 0, 1);
    await pass(100);
    expect(line.live.view.motion).toBeNull();
    await push(['walk', 0, 1], ['reach', 0, 1]);
    expect(moves(last())).toBe(true);
    c.letGoAll();
    await push(['walk', 0, 0.9], ['reach', 0, 0.9]);
    await rests();
    touch('walk');
    await push(['walk', 0, 1]);
    expect(moves(last())).toBe(true);
  });
  it('give one step without a fresh picture, and end when the picture stops', async () => {
    c.see(false, true);
    touch('walk');
    await push(['walk', 0, 1]);
    await pass(300);
    expect(last()?.velocity?.[0]).toBeGreaterThan(0);
    await pass(600);
    expect(note()).toBe('Video paused: one step at a time');
    await push(['walk', 0, 0.8]);
    await rests();
    await push(['walk', 0, 0]);
    c.see(true, true);
    await push(['walk', 0, 1]);
    await pass(1000);
    expect(last()?.velocity?.[0]).toBeGreaterThan(0);
    c.see(false, true);
    await pass(200);
    expect(line.live.view.motion).toBeNull();
  });
  it('take the arm from a stored position, and a stored position takes it from them', async () => {
    c.go(goPose('straight_up'));
    await pass(200);
    touch('lift');
    await push(['lift', 0, 1]);
    expect(c.shown.pose).toBe('');
    c.go(goPose('straight_up'));
    await push(['lift', 0, 0.9]);
    expect(c.shown.pose).toBe('straight_up');
    await pass(12_000);
    expect(poseNow(line.robot.info, line.live.view.state)).toBe('straight_up');
  });
  it('have keys beside them that turn the arm no faster at the hand than it goes out and in', async () => {
    c.choose({ speed: 'Fast' });
    const speed = async (id: string) => {
      c.press(id, 'key');
      await pass(300);
      const place = () => [tip().tip.r, at('limb_yaw') * tip().tip.r] as const;
      const [r, side] = place();
      await pass(1000);
      const [to, aside] = place();
      c.letGo(id, 'key');
      await rests();
      return Math.hypot(to - r, aside - side);
    };
    c.go(goPose('reach_forward'));
    await pass(8000);
    await rests();
    const out = await speed('arm-in');
    expect(out).toBeCloseTo(0.12, 2);
    expect(await speed('arm-right')).toBeLessThan(out + 0.01);
  });
  it('leave the gripper to its slider: it goes to a place and stops there, also beside an arm on its way', async () => {
    const [closed = 0, open = 0] = line.robot.info.joints.find((j) => j.opening)?.opening ?? [];
    c.gripTo(0.5);
    await pass(3000);
    expect(at('gripper')).toBeCloseTo((closed + open) / 2, 2);
    await rests();
    c.go(goPose('reach_down'));
    await pass(300);
    expect(c.shown.on).toEqual(expect.arrayContaining(['go-reach_down', 'grip-open']));
    c.gripTo(0.25);
    expect(c.shown.pose).toBe('reach_down');
    await pass(9000);
    expect(poseNow(line.robot.info, line.live.view.state)).toBe('reach_down');
    expect(at('gripper')).toBeCloseTo(closed + (open - closed) / 4, 2);
    c.go(goPose('reach_down')); // there already: what is left to do is the gripper
    await pass(4000);
    expect(at('gripper')).toBeCloseTo(open, 2);
    await rests();
  });
  it('count as moving while a finger is on one, so that Space and Esc stop', () => {
    touch('reach');
    expect(c.moving()).toBe(true);
    expect(c.drives()).toBe(false);
    touch('turn');
    expect(c.drives()).toBe(true);
  });
});

const hits = (): Map<string, number> => {
  const hand = handOf(line.robot.info, readUrdf(line.robot.urdf));
  const [q, around] = [c.armNow(), c.aroundNow()];
  if (!hand || !q || !around) throw new Error('no arm');
  return touches(hand, q, around);
};
describe('joysticks that turn one servo each', () => {
  const leg = (from: 'shoulder' | 'elbow', to: 'elbow' | 'wrist') => {
    const t = tip();
    return [t[to].r - t[from].r, t[to].z - t[from].z] as const;
  };
  const long = () => Math.hypot(...leg('shoulder', 'wrist'));
  const from = async (pose: string) => {
    line.robot.poseNow(pose);
    await pass(300);
  };
  const push = async (stick: StickName, right: number, up: number, ms: number) => {
    expect(c.hold(stick, 'thumb')).toBe(true);
    c.push(stick, 'thumb', right, up);
    await pass(ms);
  };
  it.each<[StickName, number, number, string, () => number]>([
    ['reach', 0, 1, 'limb_wrist', () => -tip().f], // up looks up
    ['reach', 0, -1, 'limb_wrist', () => tip().f],
    ['reach', -1, 0, 'limb_yaw', () => at('limb_yaw')], // left looks left
    ['reach', 1, 0, 'limb_yaw', () => -at('limb_yaw')],
    ['lift', 0, 1, 'limb_shoulder', () => Math.atan2(...leg('shoulder', 'elbow'))], // up leans forward
    ['lift', 0, -1, 'limb_shoulder', () => -Math.atan2(...leg('shoulder', 'elbow'))],
    ['lift', 1, 0, 'limb_elbow', long], // right stretches
    ['lift', -1, 0, 'limb_elbow', () => -long()],
  ])('%s pushed by %d, %d', async (stick, right, up, joint, goes) => {
    await from('reach_forward');
    const [was, angles] = [goes(), [...line.robot.commanded]];
    await push(stick, right, up, 500);
    expect(c.shown.paces[stick]).toBe(1);
    c.lift('thumb');
    await pass(500);
    const moved = line.robot.info.joints.filter((_, i) => line.robot.commanded[i] !== angles[i]).map((j) => j.name);
    expect(moved).toEqual([joint]);
    expect(goes()).toBeGreaterThan(was + 0.005);
  }); // prettier-ignore
  it.each<[StickName, number, number]>([
    ['reach', -1, 0],
    ['lift', 0, 1],
    ['lift', 0, -1],
    ['lift', -1, 0],
  ])('%s pushed by %d, %d moves a far hand no faster than it is led, and faster the farther it is pushed', async (stick, right, up) => {
    const place = () => {
      const { tip: t } = tip();
      return [t.r * Math.cos(at('limb_yaw')), t.r * Math.sin(at('limb_yaw')), t.z] as const;
    };
    const speed = async (by: number) => {
      await from('reach_forward');
      await push(stick, right * by, up * by, 300);
      const was = place();
      await pass(500);
      const now = place();
      c.lift('thumb');
      await rests();
      return Math.hypot(...now.map((v, k) => v - (was[k] ?? 0))) / 0.5;
    };
    const full = await speed(1);
    expect(full).toBeLessThan(0.125);
    expect(full).toBeGreaterThan(0.1);
    expect(await speed(0.5)).toBeCloseTo(full / 2, 2);
  }); // prettier-ignore
  it('give one step without a fresh picture, and end when the picture stops', async () => {
    await from('reach_forward');
    for (const [stick, right, up, joint] of [['reach', -1, 0, 'limb_yaw'], ['lift', 0, -1, 'limb_shoulder']] as const) {
      c.see(true, true);
      await push(stick, right, up, 500);
      c.see(false, true);
      await pass(200);
      expect(line.live.view.motion).toBeNull();
      expect(note()).toBe('Video paused: one step at a time');
      c.lift('thumb');
      await rests();
      const was = at(joint);
      await push(stick, right, up, 1500);
      expect(line.live.view.motion).toBeNull();
      expect(Math.abs(at(joint) - was)).toBeGreaterThan(0.02);
      expect(Math.abs(at(joint) - was)).toBeLessThan(0.3);
      c.lift('thumb');
      await rests();
    }
  }); // prettier-ignore
  it('the camera turns and tilts at once', async () => {
    await from('reach_forward');
    const angles = [...line.robot.commanded];
    await push('reach', 0.7, 0.7, 500);
    const moved = line.robot.info.joints.filter((_, i) => line.robot.commanded[i] !== angles[i]).map((j) => j.name);
    expect(moved.sort()).toEqual(['limb_wrist', 'limb_yaw']);
  });
  it.each<[StickName, number, number, string, string]>([
    ['reach', 0, 1, 'straight_up', 'The camera tilts no farther'],
    ['reach', -1, 0, 'straight_up', 'The arm turns no farther'],
    ['lift', 1, 0, 'straight_up', 'The elbow is straight'],
    ['lift', 1, 0, 'reach_forward', 'The elbow is straight'],
  ])('%s pushed by %d, %d from %s ends there and says so: %s', async (stick, right, up, pose, says) => {
    await from(pose);
    await push(stick, right, up, 6000);
    expect([c.shown.limit, note()]).toContain(says);
    expect(c.shown.paces[stick]).toBe(0); // the band does not claim what does not happen
    if (says.startsWith('The elbow')) expect(at('limb_elbow')).toBeCloseTo(0, 2);
  }); // prettier-ignore
  it('keep the hand off floor, legs and body', async () => {
    for (const [stick, right, up] of [['lift', 0, 1], ['lift', 0, -1], ['lift', -1, 0], ['reach', 0, -1]] as const)
      for (const pose of ['reach_down', 'reach_forward', 'carry', 'scan']) {
        await from(pose);
        const was = hits();
        await push(stick, right, up, 4000);
        for (const [part, deep] of hits()) expect(deep, `${stick} ${right} ${up} from ${pose}: ${part}`).toBeLessThan((was.get(part) ?? 0) + 0.002);
        c.lift('thumb');
        await pass(300);
      }
  }); // prettier-ignore
  it.each<[string, () => unknown]>([
    ['STOP', () => c.letGoAll()],
    ['a lost connection', () => line.cut()],
  ])('stand still at once with %s', async (_, ends) => {
    await from('reach_forward');
    await push('lift', 0, 1, 300);
    ends();
    await pass(600);
    const was = [...line.robot.commanded];
    await pass(1000);
    expect(line.robot.commanded).toEqual(was);
  });
  it('give no jump where a push lasts through the end of a walk', async () => {
    await from('reach_forward');
    expect(c.hold('walk', 'left')).toBe(true);
    c.push('walk', 'left', 0, 1);
    await pass(600);
    await push('reach', -1, 0, 1500);
    c.lift('left');
    let [was, most] = [at('limb_yaw'), 0];
    for (let k = 0; k < 60; k++) {
      await pass(50);
      most = Math.max(most, Math.abs(at('limb_yaw') - was));
      was = at('limb_yaw');
    }
    expect(most).toBeLessThan(0.11); // in 50 ms: 60 degrees a second, and a round that came late
  });
  it('show in the band of a walk how fast it really goes', async () => {
    expect(c.hold('walk', 'left')).toBe(true);
    c.push('walk', 'left', 0, 1);
    await pass(100);
    expect(c.shown.paces.walk).toBe(0.5); // the gentle start
    await pass(500);
    expect(c.shown.paces.walk).toBe(1);
    c.push('walk', 'left', 0, -1);
    await pass(600);
    expect(c.shown.paces.walk).toBe(0.5); // backward it walks slowly
    c.lift('left');
    await pass(2000);
    await from('reach_down');
    c.press('arm-down', 'key');
    await pass(3000);
    c.letGo('arm-down', 'key');
    expect(c.hold('walk', 'left')).toBe(true);
    c.push('walk', 'left', 0, 1);
    await pass(600);
    expect(c.shown.paces.walk).toBe(0.5); // the hand is near the floor
  });
});

describe('taking something from the floor', () => {
  const held = async (id: string, until: () => boolean) => {
    expect(c.press(id, 'finger')).toBe(true);
    for (let k = 0; k < 400 && !until(); k++) await pass(50);
    expect(until(), `${id}: ${c.shown.limit}`).toBe(true);
    c.letGo(id, 'finger');
    await pass(300);
  };
  const ahead = () => tip().tip.r + (handOf(line.robot.info, readUrdf(line.robot.urdf))?.x ?? NaN);
  const takes = async () => {
    await held('arm-down', () => c.shown.limit === 'The hand is at the floor');
    c.gripTo(0);
    for (let k = 0; k < 100 && !line.robot.gripped; k++) await pass(50);
    expect(line.robot.gripped).toBe(true);
    await held('arm-up', () => (line.robot.blocks[0]?.place.at[2] ?? 0) > 0.1);
  };
  it('25 cm ahead: Reach down, out, down, close, up', async () => {
    line.robot.blocks = [new Block(0, 0.25)];
    c.go(goPose('reach_down'));
    await pass(9000);
    expect(at('gripper')).toBeCloseTo(0.71, 2);
    await held('arm-out', () => ahead() > 0.245);
    await takes();
    // it stays in the jaws through a stored position, which does not open them
    c.go(goPose('carry'));
    await pass(9000);
    c.go(goPose('reach_down'));
    await pass(9000);
    expect(line.robot.gripped).toBe(true);
    c.go('grip-open');
    await pass(3000);
    expect(line.robot.gripped).toBe(false);
    expect(line.robot.blocks[0]?.place.at[2]).toBeCloseTo(0.02, 3);
  });
  it('20 cm ahead and 12 cm to the left: one step aside first, with the floor in view', async () => {
    line.robot.blocks = [new Block(-0.12, 0.2)];
    c.go(goPose('reach_down'));
    await pass(9000);
    await held('walk-left', () => line.robot.stand.x < -0.112);
    await pass(1500);
    const off = 0.2 - line.robot.stand.y - 0.18;
    if (off > 0.004) await held('arm-out', () => ahead() > 0.198);
    await takes();
  });
});

describe('the speed', () => {
  const ahead = () => last()?.velocity?.[0];
  const top = () => line.robot.info.max_speed?.[0] ?? 0;
  it('when higher applies from the next push, when lower at once; Shift is Fast while it is held', async () => {
    c.press('walk-forward', 'key');
    await pass(400);
    c.choose({ speed: 'Fast' });
    await pass(400);
    expect(ahead()).toBeCloseTo(top() / 2, 9);
    expect(c.shown).toMatchObject({ speed: 'Slow', chosen: 'Fast' });
    c.setShift(true);
    await pass(100);
    expect(ahead()).toBeCloseTo(top(), 9);
    c.setShift(false);
    await pass(100);
    expect(ahead()).toBeCloseTo(top() / 2, 9);
    c.letGo('walk-forward', 'key');
    await rests();
    expect(c.shown.speed).toBe('Fast');
    c.press('walk-forward', 'key');
    await pass(400);
    expect(ahead()).toBeCloseTo(top(), 9);
    c.choose({ speed: 'Normal' });
    await pass(100);
    expect(ahead()).toBeCloseTo(0.75 * top(), 9);
  });
});
