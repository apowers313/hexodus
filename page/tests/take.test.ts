import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { chain, DEG, handOf } from '../src/robot/hand.ts';
import type { Vec } from '../src/robot/shape.ts';
import { readUrdf } from '../src/robot/shape.ts';
import { Controls } from '../src/ui/controls.ts';
import { seenAt, type Take } from '../src/ui/take.ts';
import { draw, HEIGHT, LENS, WIDTH } from '../fake/room.ts';
import { type Laid, lay } from '../fake/mockup/things.ts';
import { Line, now, pass as passes } from './line.ts';

const CAMERA = { frame: 'camera_color', lens: LENS, high: HEIGHT };
let line: Line;
let c: Controls;
let take: Take;
let end: () => void;
/** As on the page, where it looks at what goes on every 50 ms. */
const pass = async (ms: number) => {
  for (let k = 0; k < ms; k += 50) {
    await passes(Math.min(50, ms - k));
    take.tick();
  }
};
beforeEach(async () => {
  vi.useFakeTimers();
  line = new Line();
  line.robot.standNow();
  line.robot.poseNow('look_ahead');
  c = new Controls({ live: line.live, info: line.robot.info, shape: readUrdf(line.robot.urdf) }, now);
  end = c.start();
  take = c.take;
  take.sees(CAMERA);
  await pass(300);
  void line.live.take();
  await pass(300);
});
afterEach(() => {
  end();
  line.end();
  vi.useRealTimers();
});
const things = (list: Laid[]) => lay(line.robot, list);
/** Passes time until this holds, and says whether it did. Counted in steps, so a slow computer changes nothing. */
const until = async (holds: () => boolean, seconds = 30) => {
  for (let k = 0; k < seconds * 10 && !holds(); k++) await pass(100);
  return holds();
};
const looks = async () => {
  take.look();
  expect(await until(() => !take.get().goes)).toBe(true);
  await pass(500);
};
/** Holds the button until it has done what it does. */
const holds = async () => {
  take.hold();
  expect(await until(() => take.get().ended !== '')).toBe(true);
  const { ended } = take.get();
  take.release();
  await pass(300);
  return ended;
};
const tip = (angles = line.robot.measured) => {
  const { info } = line.robot;
  const hand = handOf(info, readUrdf(line.robot.urdf));
  if (!hand) throw new Error('no arm');
  return chain(hand, Object.fromEntries(info.joints.map((j, i) => [j.name, angles[i] ?? 0])));
};
/**
 * Presses on the middle of what the camera's picture shows in this color, as a finger does: where it truly lies is used for
 * nothing. Of two such things, the one with more of it in the picture.
 */
const COLORS = {
  red: (r: number, g: number, b: number) => r > 105 && g < 0.7 * r && b < 0.5 * r,
  blue: (r: number, g: number, b: number) => b > 90 && r < 0.6 * b && g < 0.75 * b,
};
const FINE = 2.5; // the robot's camera has so many times the points of the fake one
const [WIDE, HIGH] = [WIDTH * FINE, HEIGHT * FINE];
const lens = { ...LENS, fx: LENS.fx * FINE, fy: LENS.fy * FINE, cx: LENS.cx * FINE, cy: LENS.cy * FINE };
const presses = async (color: keyof typeof COLORS, where: 'front' | 'middle' | 'back' = 'middle') => {
  const { robot } = line;
  const seat = robot.seat(robot.info.sensors.find((s) => s.kinds.includes('color'))?.frame ?? '');
  if (!seat) throw new Error('no camera');
  const rgba = draw(robot.stand, seat, robot.round, robot.things(), FINE);
  const left = new Set<number>();
  for (let k = 0; k < WIDE * HIGH; k++) if (COLORS[color](rgba[4 * k] ?? 0, rgba[4 * k + 1] ?? 0, rgba[4 * k + 2] ?? 0)) left.add(k);
  let most: number[] = [];
  for (const from of left) {
    const [blob, next] = [[] as number[], [from]];
    left.delete(from);
    for (let k = next.pop(); k !== undefined; k = next.pop()) {
      blob.push(k);
      for (const n of [k - 1, k + 1, k - WIDE, k + WIDE]) if (left.delete(n)) next.push(n);
    }
    if (blob.length > most.length) most = blob;
  }
  expect(most.length).toBeGreaterThan(200);
  const mean = (list: number[], of: (k: number) => number) => list.reduce((sum, k) => sum + of(k), 0) / list.length;
  const row = (k: number) => Math.floor(k / WIDE);
  const [top, foot] = [Math.min(...most.map(row)), Math.max(...most.map(row))];
  // as near to the lower or upper edge of what is seen of it as a finger gets, and there in the middle
  const v = where === 'middle' ? mean(most, row) : Math.round(where === 'front' ? foot - (foot - top) * 0.1 : top + (foot - top) * 0.1);
  const u = mean(where === 'middle' ? most : most.filter((k) => row(k) === v), (k) => k % WIDE);
  expect(take.press(seat, lens, u, v, { data: rgba, width: WIDE, height: HIGH })).toBe(true);
  await pass(100);
}; // prettier-ignore
const over = () => tip().tip.z + (c.aroundNow()?.body.height ?? 0);

const seat = () => {
  const at = line.robot.seat(CAMERA.frame);
  if (!at) throw new Error('no camera');
  return at;
};
/** How far this place of the floor is from the nearer of upper and lower edge of the picture, in parts of its height. */
const inside = (ahead: number) => {
  const v = seenAt(seat(), LENS, [ahead, 0, -(c.aroundNow()?.body.height ?? 0)])?.[1] ?? NaN;
  return Math.min(v, HEIGHT - v) / HEIGHT;
};
const nearEdge = () =>
  Math.min(
    ...take
      .zone()
      .filter((p) => Math.abs(p[1]) < 0.02)
      .map((p) => p[0]),
  );
/** The picture shows the near edge of what the hand can take, and the floor half a meter ahead. */
const sees = () => {
  expect(inside(nearEdge())).toBeGreaterThan(0);
  expect(inside(0.5)).toBeGreaterThan(0);
};

describe('taking from the floor', () => {
  it.each(['body-up', 'body-down'])('with the body as far as %s goes, the picture shows the near part of what the hand can take and the floor ahead, too', async (key) => {
    c.press(key, 'key');
    await pass(6000);
    c.letGo(key, 'key', false);
    await pass(1000);
    await looks();
    expect(inside(nearEdge() + 0.03)).toBeGreaterThan(0);
    expect(inside(0.5)).toBeGreaterThan(0);
  }); // prettier-ignore
  it.each([0, 150])(
    'opened with the hand low, it goes up to that picture, also over a connection %i ms long',
    async (delay) => {
      c.go('go-reach_down');
      expect(await until(() => c.get().pose === '')).toBe(true);
      c.press('arm-down', 'key');
      await pass(3000);
      c.letGo('arm-down', 'key', false);
      await pass(500);
      expect(over()).toBeLessThan(0.06);
      line.delay = delay;
      await pass(1000);
      await looks();
      sees();
    },
  );
  it('after nothing was taken goes back up to that picture in the same hold, and stops when the button comes up', async () => {
    const [block] = things([{ kind: 'block', at: [0.24, 0] }]);
    await looks();
    take.markAt([0.2, 0.05, 0]);
    take.hold();
    expect(await until(() => take.get().ended !== '')).toBe(true);
    expect(take.get()).toMatchObject({ ended: 'Nothing taken. Press on it again', goes: true });
    take.release();
    await pass(600);
    const was = [...line.robot.commanded];
    await pass(1500);
    expect(line.robot.commanded).toEqual(was);
    expect(take.get()).toMatchObject({ does: 'look', goes: false });
    // the next hold goes on with it
    take.hold();
    expect(await until(() => !take.get().goes)).toBe(true);
    take.release();
    await pass(500);
    sees();
    await presses('red');
    expect(await holds()).toBe('Holding');
    expect(block?.taken).toBe(true);
  });
  it.each([0, 20, 45, 70].flatMap((turn) => (['front', 'middle', 'back'] as const).map((where) => [turn, where] as const)))('takes a block turned by %i degrees that was pressed at its %s', async (turn, where) => {
    // 35 mm wide: 40 standing diagonally leave the leaning jaws 3 mm to each side, as much as the picture may be off
    const [block] = things([{ kind: 'block', at: [0.23, 0.03], turn, side: 0.035 }]);
    await looks();
    await presses('red', where);
    expect(take.get().does).toBe('take');
    expect(await holds()).toBe('Holding');
    expect(block?.taken).toBe(true);
  }); // prettier-ignore
  it.each([[0.2, 0], [0.24, -0.04], [0.19, 0.03]])('takes a block 6 cm high by its middle, and the palm does not press on it: %f ahead, %f to the left', async (ahead, left) => {
    const [block] = things([{ kind: 'block', at: [ahead, left], side: 0.024, high: 0.06 }]);
    await looks();
    await presses('red');
    take.hold();
    expect(await until(() => take.get().step === 'close')).toBe(true);
    // The pads are below the middle of the jaws, and their bars and the palm above it. The picture tells the height to a
    // centimeter, and the joints of the fake robot tremble a little: now and then it takes the block for one of 5 cm.
    expect(over()).toBeGreaterThan(0.04);
    expect(over()).toBeLessThan(0.075);
    expect(await until(() => take.get().ended !== '')).toBe(true);
    expect(take.get().ended).toBe('Holding');
    expect(block?.taken).toBe(true);
  }); // prettier-ignore
  it('puts a high thing down from where it took it, and does not press it into the floor', async () => {
    const [block] = things([{ kind: 'block', at: [0.2, 0], side: 0.024, high: 0.06 }]);
    await looks();
    await presses('red');
    expect(await holds()).toBe('Holding');
    await pointsTo(0.23, -0.03, 0);
    take.hold();
    expect(await until(() => take.get().step === 'open')).toBe(true);
    expect(over()).toBeGreaterThan(0.05);
    expect(await until(() => take.get().ended !== '')).toBe(true);
    expect(take.get().ended).toBe('Gripper opened. Check where it lies');
    expect(block?.taken).toBe(false);
  });
  it('goes all the way down in the same hold where the thing is lower than the picture told', async () => {
    const [block] = things([{ kind: 'block', at: [0.2, 0], side: 0.02 }]);
    await looks();
    await presses('red');
    Object.assign(take, { tall: 0.07 });
    expect(await holds()).toBe('Holding');
    expect(block?.taken).toBe(true);
  });
  it('looks at the floor from the near edge of its reach to half a meter ahead, and asks for a press', async () => {
    await looks();
    sees();
    // where the hand points nobody has chosen: nothing is offered there, and a hold moves nothing
    expect(take.get()).toMatchObject({ at: undefined, does: '', why: 'Press on the thing' });
    expect(take.over()).toBeUndefined();
    const before = [...line.robot.commanded];
    expect(take.hold()).toBe(false);
    take.release();
    await pass(500);
    expect(line.robot.commanded).toEqual(before);
  });
  it.each(['carry', 'straight_up', 'reach_forward', 'scan'])('gets there from %s, where the hand was tilted by hand', async (pose) => {
    line.robot.poseNow(pose);
    await pass(300);
    c.press('arm-tilt-down', 'key');
    await pass(500);
    c.letGo('arm-tilt-down', 'key', false);
    await pass(500);
    await looks();
    sees();
  }); // prettier-ignore
  it.each([[0.2, 0], [0.16, 0.01], [0.26, 0.03], [0.24, -0.05]])('takes a block %f ahead and %f to the left by one hold', async (ahead, left) => {
    const [block] = things([{ kind: 'block', at: [ahead, left] }]);
    await looks();
    await presses('red');
    expect(take.get().does).toBe('take');
    expect(await holds()).toBe('Holding');
    expect(block?.taken).toBe(true);
    expect(over()).toBeGreaterThan(0.14); // and it is brought up again
  }); // prettier-ignore
  it('stops within 20 mm when the button comes up, and goes on from there', async () => {
    const [block] = things([{ kind: 'block', at: [0.22, 0] }]);
    await looks();
    await presses('red');
    take.hold();
    expect(await until(() => take.get().step === 'down')).toBe(true);
    await pass(1200);
    const at = over();
    take.release();
    await pass(600); // what was ordered already is still done
    const was = over();
    expect(at - was).toBeLessThan(0.02);
    expect(was).toBeGreaterThan(0.045);
    expect(was).toBeLessThan(0.14);
    const ordered = [...line.robot.commanded]; // what the servos report is never twice the same
    await pass(2000);
    expect(line.robot.commanded).toEqual(ordered);
    expect(await holds()).toBe('Holding');
    expect(block?.taken).toBe(true);
    expect(over()).toBeGreaterThan(0.14);
  });
  it.each([0, 22.5, 45, 67.5, 90, 112.5, 135, 157.5].flatMap((turn) => [[turn, 0.21, 0], [turn, 0.24, -0.05]] as const))('takes a pen that lies turned by %f degrees, %f ahead and %f to the left, once the bars lie across it', async (turn, ahead, left) => {
    const [pen] = things([{ kind: 'pen', at: [ahead, left], turn }]);
    await looks();
    await presses('blue');
    // the handle led across the pen; the jaws come down with the pen across their line at the turn of the arm there
    const swing = Math.atan2(left, ahead - (handOf(line.robot.info, readUrdf(line.robot.urdf))?.x ?? 0));
    take.turnTo((((180 - turn) % 180) - 90) * DEG + swing);
    const before = [...line.robot.commanded];
    await pass(300);
    expect(line.robot.commanded).toEqual(before); // and nothing has moved by that
    expect(await holds()).toBe('Holding');
    expect(pen?.taken).toBe(true);
  }); // prettier-ignore
  /** A finger on this place, so high over the floor: what the jaws hold hides a part of the picture. */
  const pointsTo = async (ahead: number, left: number, high: number) => {
    const seat = line.robot.seat(line.robot.info.sensors.find((s) => s.kinds.includes('color'))?.frame ?? '');
    const spot = seat && seenAt(seat, LENS, [ahead, left, high - line.robot.stand.height]);
    expect(spot && take.press(seat, LENS, ...spot)).toBe(true);
    await pass(100);
  };
  it.each([0.07, 0.045].flatMap((high) => [[high, 0.24, -0.04, 0.03], [high, 0.24, 0.04, -0.03], [high, 0.26, -0.03, 0.03], [high, 0.25, -0.05, 0.03]] as const))('puts what it holds into a cup pressed %f over the floor, %f ahead and %f to the left, from above', async (high, ahead, left, from) => {
    const [block] = things([
      { kind: 'block', at: [0.19, from] },
      { kind: 'cup', at: [ahead, left] },
    ]);
    await looks();
    await presses('red');
    expect(await holds()).toBe('Holding');
    await pointsTo(ahead, left, high);
    expect(take.get().does).toBe('put');
    // what the page does not know it does not say
    expect(await holds()).toMatch(/Opened just above it|Check where it lies/);
    expect(block?.taken).toBe(false);
    const [x, y, z] = block?.place.at ?? [0, 0, 0];
    // in the room: x to the right, y ahead. All of the block is within the walls, whose inner sides are 39 mm from the middle
    expect(Math.abs(x + left)).toBeLessThan(0.021);
    expect(Math.abs(y - ahead)).toBeLessThan(0.021);
    expect(z).toBeCloseTo(0.024, 3); // on the bottom of the cup
  }); // prettier-ignore
  it('says that it touched something when that is so', async () => {
    const [block] = things([
      { kind: 'block', at: [0.19, 0.03] },
      { kind: 'cup', at: [0.24, -0.04] },
    ]);
    await looks();
    await presses('red');
    expect(await holds()).toBe('Holding');
    await pointsTo(0.24, 0.0, 0);
    expect(await holds()).toBe('Touched something. Opened just above it');
    expect(block?.taken).toBe(false);
    expect(over()).toBeGreaterThan(0.14);
  });
  it('puts down on the floor', async () => {
    const [block] = things([{ kind: 'block', at: [0.19, 0.03] }]);
    await looks();
    await presses('red');
    await holds();
    await pointsTo(0.23, -0.03, 0);
    expect(await holds()).toBe('Gripper opened. Check where it lies');
    // the hand leans, so it points past what it has put down: no bars there, and the button goes on to where all is seen
    expect(take.get()).toMatchObject({ at: undefined, does: 'look' });
    expect(take.over()).toBeUndefined();
    expect(block?.taken).toBe(false);
    expect(block?.place.at[2]).toBeCloseTo(0.02, 3);
  });
  it('walks to a mark that is out of reach, and then takes', async () => {
    const [block] = things([{ kind: 'block', at: [0.2, 0.12] }]);
    await looks();
    await presses('red');
    expect(take.get().does).toBe('walk');
    expect(await holds()).toBe('Check the mark');
    expect(Math.abs(take.get().at?.[1] ?? 1)).toBeLessThan(0.03); // the mark has stayed on its place of the floor
    expect(take.get().does).toBe('take');
    expect(await holds()).toBe('Holding');
    expect(block?.taken).toBe(true);
  });
  const walking = async () => {
    await looks();
    take.markAt([0.6, 0, 0]);
    expect(c.press('take-hold', 'finger')).toBe(true);
    expect(await until(() => line.live.view.motion?.way !== undefined)).toBe(true);
  };
  it.each<[string, () => unknown]>([
    ['the button coming up', () => c.letGo('take-hold', 'finger')],
    ['a second finger', () => take.second('another')],
    ['a picture that stands still', () => c.see(false, true)],
  ])('ends its walk at once with %s: no wish to walk is sent after that', async (_, ends) => {
    await walking();
    line.sent = [];
    ends();
    await pass(1000);
    expect(line.sent.filter((m) => m.t === 'wish' && m.velocity?.some(Boolean))).toEqual([]);
  });
  it('walks slowly to the mark, whatever speed is chosen for the keys', async () => {
    c.choose({ speed: 'Fast' });
    await walking();
    await pass(1000);
    expect(line.live.view.motion?.way?.[0]).toBeCloseTo((line.robot.info.max_speed?.[0] ?? 0) / 2, 3);
    take.release('finger');
  });
  // twenty places before the robot, five of them so far to a side or ahead that the arm alone does not get there
  const PLACES: [number, number][] = [
    [0.16, 0], [0.18, 0.02], [0.2, -0.03], [0.22, 0.04], [0.24, -0.05], [0.26, 0.05], [0.27, -0.02], [0.17, -0.01], [0.19, 0.01], [0.21, 0],
    [0.23, 0.03], [0.25, -0.04], [0.26, 0], [0.22, -0.02], [0.2, 0.03], [0.21, 0.12], [0.2, -0.13], [0.33, 0], [0.31, 0.08], [0.18, 0.09],
  ]; // prettier-ignore
  it.each(PLACES)('takes a block %f ahead and %f to the left in two holds at most', async (ahead, left) => {
    const [block] = things([{ kind: 'block', at: [ahead, left] }]);
    await looks();
    await presses('red');
    const first = take.get().does;
    expect(['take', 'walk']).toContain(first);
    if (first === 'walk') {
      expect(await holds()).toBe('Check the mark');
      await presses('red'); // as the note asks
    }
    expect(take.get().does).toBe('take');
    expect(await holds()).toBe('Holding');
    expect(block?.taken).toBe(true);
  });
  it.each(['close', 'up'] as const)('goes on lifting when the button came up during %s', async (step) => {
    const [block] = things([{ kind: 'block', at: [0.2, 0] }]);
    await looks();
    await presses('red');
    take.hold();
    expect(await until(() => take.get().step === step)).toBe(true);
    await pass(step === 'up' ? 800 : 100);
    take.release();
    await pass(1000);
    expect(take.get().does).toBe(step === 'up' ? 'lift' : 'take');
    take.hold();
    let lowest = 1;
    expect(await until(() => ((lowest = Math.min(lowest, step === 'up' && !block?.taken ? 0 : 1)), take.get().ended !== ''))).toBe(true);
    expect(lowest).toBe(1); // it was not let go of on the way
    expect(take.get().ended).toBe('Holding');
    expect(block?.taken).toBe(true);
    expect(over()).toBeGreaterThan(0.14);
  }); // prettier-ignore
  it('goes to the floor view also while the arm is on its way elsewhere', async () => {
    await looks();
    take.leave();
    c.go('go-look_ahead');
    await pass(500);
    await looks();
    sees();
  });
  it('offers the way back where the hand does not point at the floor', async () => {
    c.go('go-look_ahead');
    await pass(300);
    expect(take.get().does).toBe('look');
    take.hold();
    expect(await until(() => !take.get().goes)).toBe(true);
    take.release();
    await pass(300);
    sees();
    expect(take.get().why).toBe('Press on the thing');
  });
  it('keeps the mark while a key turns the wrist, and not when one moves the hand', async () => {
    await looks();
    take.markAt([0.24, -0.04, 0] as Vec);
    await pass(200);
    c.press('arm-roll-left', 'key U');
    await pass(500);
    c.letGo('arm-roll-left', 'key U', false);
    await pass(500);
    expect(take.get().set).toBe(true);
    expect(take.get().at?.[0]).toBeCloseTo(0.24, 2);
    c.press('arm-out', 'key I');
    await pass(800);
    c.letGo('arm-out', 'key I', false);
    await pass(300);
    expect(take.get().set).toBe(false);
  });
  it('takes a block also with servos that give way under the arm', async () => {
    const [block] = things([{ kind: 'block', at: [0.22, 0.02] }]);
    const { robot } = line;
    const elbow = robot.info.joints.findIndex((j) => j.name === c.hand?.tilts[1]);
    const sign = c.hand?.signs[1] ?? 1;
    // what a robot was measured to do: the elbow stands 0.038 rad from where it is ordered to be, on the heavy side
    const serve = (robot as unknown as { serve: () => void }).serve.bind(robot);
    (robot as unknown as { serve: () => void }).serve = () => {
      serve();
      if (typeof robot.commanded[elbow] === 'number') robot.measured[elbow] = robot.commanded[elbow] + sign * 0.038;
    };
    await pass(500);
    await looks();
    await presses('red');
    expect(await holds()).toBe('Holding');
    expect(block?.taken).toBe(true);
  });
  it.each([
    ['says nothing that it does not know, and lets nothing fall, where the robot never says that it holds', 9, 'Look whether it was taken'],
    ['closes once more on what slipped a little', 2, 'Holding'],
  ])('%s', async (_, from, says) => {
    const [block] = things([{ kind: 'block', at: [0.22, 0] }]);
    await looks();
    let [closes, last] = [0, ''];
    const begins: number[] = [];
    c.subscribe(() => {
      const { step } = take.get();
      if (step === 'close' && last !== step) begins[closes++] = line.sent.length;
      last = step;
    });
    const { robot } = line;
    const state = robot.state.bind(robot);
    robot.state = (...args) => ({ ...state(...args), gripped: robot.gripped && closes >= from });
    await presses('red');
    expect(await holds()).toBe(says);
    expect(block?.taken).toBe(true);
    // the robot takes an angle that it was asked for before for no new order, and would not press again
    const least = (from = 0, to?: number) => Math.min(...line.sent.slice(from, to).map((m) => (m.t === 'wish' && m.joints?.['gripper']) || 1));
    expect(least(begins[1])).toBeLessThan(least(begins[0], begins[1]) - 0.005);
  }); // prettier-ignore
  it.each(['close', 'up'] as const)('closes on at once when what it holds turns between the jaws and is loose then, during %s', async (when) => {
    const [block] = things([{ kind: 'block', at: [0.22, 0] }]);
    await looks();
    await presses('red');
    const { robot } = line;
    const state = robot.state.bind(robot);
    line.sent = [];
    let [held, at] = [0, NaN];
    let least = Infinity;
    // after some reports of holding it is loose, until the jaws are told to go closer together than before
    robot.state = (...args) => {
      const now = state(...args);
      if (now.gripped && take.get().step === when) held++;
      const asked = line.sent.map((m) => (m.t === 'wish' && m.joints?.['gripper']) || Infinity);
      least = Math.min(...asked);
      if (held > 2 && Number.isNaN(at)) at = least;
      return { ...now, gripped: now.gripped && (Number.isNaN(at) || least < at - 0.02) };
    };
    const steps: string[] = [];
    c.subscribe(() => { if (take.get().step !== steps.at(-1)) steps.push(take.get().step); });
    expect(await holds()).toBe('Holding');
    expect(least).toBeLessThan(at - 0.02);
    expect(steps.filter((step) => step === 'close')).toHaveLength(1);
    expect(block?.taken).toBe(true);
  }); // prettier-ignore
  const jaws = () => line.robot.commanded[line.robot.info.joints.findIndex((j) => j.opening)] ?? NaN;
  const ordered = () => tip(line.robot.commanded);
  /** This servo reports to and fro by so much, as one under load does. */
  const flickers = (joint: string, by: number) => {
    const { robot } = line;
    const i = robot.info.joints.findIndex((j) => j.name === joint);
    const state = robot.state.bind(robot);
    let n = 0;
    robot.state = (...args) => {
      const now = state(...args);
      return {
        ...now,
        measured: now.measured.map((v, k) => (k === i && v !== null && Math.floor(n++ / 3) % 2 ? v + by : v)),
      };
    };
  };
  it.each<[string, () => string | undefined, number]>([
    ['no servo', () => undefined, 0],
    ['a servo of a leg', () => line.robot.info.joints.find((j) => !j.direct)?.name, 0.012],
    ['the shoulder', () => c.hand?.tilts[0], 0.015],
    ['the elbow', () => c.hand?.tilts[1], -0.015],
    ['the wrist', () => c.hand?.tilts[2], 0.015],
  ])('notices at once that the hand stands on the rim of a cup, and presses no harder, while %s flickers', async (_, joint, by) => {
    things([{ kind: 'cup', at: [0.24, 0] }]);
    await looks();
    take.markAt([0.2, 0, 0]);
    flickers(joint() ?? '', by);
    take.hold();
    expect(await until(() => take.get().step === 'down')).toBe(true);
    let [stands, last, deepest] = [0, over(), 0];
    for (; take.get().step === 'down' && stands < 5000; stands += 50) {
      await pass(50);
      if (Math.abs(over() - last) > 0.001) [stands, last] = [0, over()];
      deepest = Math.max(deepest, tip().tip.z - ordered().tip.z);
    }
    expect(stands).toBeLessThan(1500);
    expect(deepest).toBeLessThan(0.025);
    expect(await until(() => take.get().ended !== '')).toBe(true);
    expect(take.get().ended).toBe('The hand touched something');
  }); // prettier-ignore
  const wordless = () => {
    const { robot } = line;
    const state = robot.state.bind(robot);
    robot.state = (...args) => ({ ...state(...args), gripped: false });
  };
  it('lets nothing fall on the way to the floor view, though the robot does not say that it holds', async () => {
    const [block] = things([{ kind: 'block', at: [0.22, 0] }]);
    await looks();
    wordless();
    await presses('red');
    expect(await holds()).toBe('Look whether it was taken');
    c.go('take-view'); // ahead
    expect(await until(() => !c.get().on.length)).toBe(true);
    c.go('take-view'); // and at the floor again
    expect(await until(() => !take.get().goes)).toBe(true);
    await pass(1500);
    expect(block?.taken).toBe(true);
  });
  it.each([0, 100])(
    'jaws that open to put down do not close again when the button comes up, with %i ms each way',
    async (delay) => {
      things([{ kind: 'block', at: [0.19, 0.03] }]);
      await looks();
      await presses('red');
      expect(await holds()).toBe('Holding');
      await pointsTo(0.23, -0.03, 0);
      line.delay = delay;
      await pass(3000);
      take.hold();
      expect(await until(() => take.get().step === 'open')).toBe(true);
      await pass(400);
      take.release();
      let widest = jaws();
      for (let k = 0; k < 40; k++) {
        await pass(50);
        expect(jaws()).toBeGreaterThan(widest - 1e-3);
        widest = Math.max(widest, jaws());
      }
      expect(widest).toBeLessThan(0.6); // and they stopped on their way
    },
  );
  it('the button that comes up while the jaws close once more loosens nothing', async () => {
    const [block] = things([{ kind: 'block', at: [0.22, 0] }]);
    await looks();
    wordless();
    await presses('red');
    take.hold();
    let closes = 0;
    let last = '';
    c.subscribe(() => {
      const { step } = take.get();
      if (step === 'close' && last !== step) closes++;
      last = step;
    });
    expect(await until(() => closes === 2)).toBe(true);
    await pass(200);
    const was = jaws();
    take.release();
    for (let k = 0; k < 40; k++) {
      await pass(50);
      expect(jaws()).toBeLessThan(was + 1e-3);
    }
    expect(block?.taken).toBe(true);
  });
  it.each([100, 400, 1200])('the button that comes up %i ms after the jaws began to close stops them, also round a thing that gives way', async (after) => {
    things([{ kind: 'block', at: [0.22, 0] }]);
    await looks();
    wordless();
    await presses('red');
    take.hold();
    expect(await until(() => take.get().step === 'close')).toBe(true);
    await pass(after);
    const was = jaws();
    take.release();
    line.sent = [];
    await pass(1500);
    const asked = line.sent.flatMap((m) => (m.t === 'wish' && m.joints?.['gripper'] !== undefined ? [m.joints['gripper']] : []));
    expect(asked.length).toBeGreaterThan(0); // else the robot goes on to what it was asked for last
    expect(Math.min(...asked)).toBeGreaterThan(was - 0.05); // what it was ordered since its last report
    expect(jaws()).toBeGreaterThan(was - 0.05);
  }); // prettier-ignore
  /**
   * Shoulder, elbow and wrist stand so many times 0.02, 0.038 and 0.02 rad below their orders, as they were measured to do,
   * and the legs give way until the body is so many centimeters lower.
   */
  const sag = async (times: number) => {
    const { robot } = line;
    const { tilts, signs } = c.hand ?? { tilts: [], signs: [] };
    const arm = tilts.map((n, k) => [n, (signs[k] ?? 1) * ([0.02, 0.038, 0.02][k] ?? 0) * times] as const);
    const { height } = robot.stand;
    const knees = robot.info.joints.filter((j) => j.name.endsWith('_lower')).map((j) => j.name);
    expect(knees).toHaveLength(6);
    for (let by = 0; robot.stand.height > height - 0.01 * times && by < 0.5; by += 0.01) {
      robot.sags = Object.fromEntries([...arm, ...knees.map((n) => [n, by] as const)]);
      await pass(100);
    }
    expect(robot.stand.height).toBeLessThan(height - 0.0099 * times);
    await pass(500);
  };
  const truly = () => tip().tip.z + line.robot.stand.height;
  it.each([1, 2].flatMap((times) => [[times, 0.22, 0.02], [times, 0.2, -0.02], [times, 0.25, -0.03]] as const))('takes a block and puts it down with an arm that sags %i times as far as measured: %f ahead, %f to the left', async (times, ahead, left) => {
    const [block] = things([{ kind: 'block', at: [ahead, left] }]);
    await sag(times);
    await looks();
    await presses('red');
    take.hold();
    expect(await until(() => take.get().step === 'close')).toBe(true);
    // the jaws are 3 cm over the floor, or at the height of the thing, which the picture tells to a centimeter
    expect(truly()).toBeGreaterThan(0.022);
    expect(truly()).toBeLessThan(0.05);
    expect(await until(() => take.get().ended !== '')).toBe(true);
    expect(take.get().ended).toBe('Holding');
    expect(block?.taken).toBe(true);
    expect(truly()).toBeGreaterThan(0.13);
    take.release();
    await pass(300);
    await pointsTo(0.24, -0.02, 0);
    expect(await holds()).toBe('Gripper opened. Check where it lies');
    expect(block?.taken).toBe(false);
    // a press on the bare floor is taken for one on something 4.5 cm high, which is a centimeter nearer
    expect(Math.abs((block?.place.at[0] ?? 1) - 0.02)).toBeLessThan(0.015);
    expect(Math.abs((block?.place.at[1] ?? 1) - 0.23)).toBeLessThan(0.015);
  }); // prettier-ignore
  it.each([1, 2])(
    'shows the floor to half a meter ahead also with an arm that sags %i times as far as measured',
    async (times) => {
      await sag(times);
      await looks();
      const v = seenAt(seat(), LENS, [0.5, 0, -line.robot.stand.height])?.[1] ?? NaN;
      expect(v).toBeGreaterThan(0);
    },
  );
  it('steps back from what lies too near for the hand under a low body, until it can be taken', async () => {
    await sag(2);
    await looks();
    take.markAt([0.17, 0, 0]);
    expect(take.get().does).toBe('walk');
    expect(await holds()).toBe('Check the mark');
    expect(take.get().does).toBe('take');
  });
  it('steps back from a place too near to put something down there from above, under a low body', async () => {
    things([{ kind: 'block', at: [0.22, 0] }]);
    await sag(2);
    await looks();
    await presses('red');
    expect(await holds()).toBe('Holding');
    take.markAt([0.2, 0, 0]);
    expect(take.get().does).toBe('walk');
    expect(await holds()).toBe('Check the mark');
    expect(take.get().does).toBe('put');
  });
  it.each([1, 2])('puts a block into a cup, and stops on the rim of one, with an arm that sags %i times as far as measured', async (times) => {
    const [block] = things([{ kind: 'block', at: [0.19, 0.03] }, { kind: 'cup', at: [0.24, -0.04] }]);
    await sag(times);
    await looks();
    take.markAt([0.2, -0.04, 0]); // its near wall
    take.hold();
    let deepest = 0;
    let free = 0;
    expect(await until(() => {
      const { step } = take.get();
      if (step === 'over') free = ordered().tip.z - tip().tip.z;
      if (step === 'down') deepest = Math.max(deepest, tip().tip.z - ordered().tip.z + free);
      return take.get().ended !== '';
    })).toBe(true);
    expect(take.get().ended).toBe('The hand touched something');
    expect(deepest).toBeLessThan(0.03);
    expect(await until(() => !take.get().goes)).toBe(true);
    take.release();
    await pass(500);
    await presses('red');
    expect(await holds()).toBe('Holding');
    await pointsTo(0.24, -0.04, 0.045);
    expect(await holds()).toMatch(/Opened just above it|Check where it lies/);
    expect(block?.taken).toBe(false);
    expect(Math.hypot((block?.place.at[0] ?? 1) - 0.04, (block?.place.at[1] ?? 1) - 0.24)).toBeLessThan(0.025);
  }); // prettier-ignore
  it.each(['Slow', 'Fast'] as const)('goes slowly with %s chosen: to the view, over the mark, down, up, and back to look ahead', async (speed) => {
    things([{ kind: 'block', at: [0.24, -0.05] }]);
    c.choose({ speed });
    c.setShift(speed === 'Fast');
    /** The most in a fifth of a second of what was ordered: meters a second, and degrees a second of the hand. */
    const fastest = async (done: () => boolean) => {
      let [meters, turns] = [0, 0];
      const yaw = line.robot.info.joints.findIndex((j) => j.name === c.hand?.yaw);
      for (let k = 0; k < 300 && !done(); k++) {
        const [was, at] = [ordered(), line.robot.commanded[yaw] ?? 0];
        await pass(200);
        const is = ordered();
        const aside = ((line.robot.commanded[yaw] ?? 0) - at) * is.tip.r;
        meters = Math.max(meters, Math.hypot(is.tip.r - was.tip.r, is.tip.z - was.tip.z, aside) / 0.2);
        turns = Math.max(turns, Math.abs(is.f - was.f) / DEG / 0.2);
      }
      expect(done()).toBe(true);
      return [meters, turns];
    };
    const slow = ([meters, turns]: number[]) => {
      expect(meters).toBeLessThan(0.055); // 0.04, and what the wishes of one moment more make of it
      expect(turns).toBeLessThan(28);
    };
    c.go('take-view');
    slow(await fastest(() => !take.get().goes));
    await pass(500);
    await presses('red');
    take.hold();
    slow(await fastest(() => take.get().ended !== ''));
    take.release();
    await pass(500);
    c.go('take-view');
    expect((await fastest(() => !c.get().on.length))[1]).toBeLessThan(28);
  }); // prettier-ignore
  it('walks no more once it asks to check the mark, however short the last leg was', async () => {
    await looks();
    take.markAt([0.273, 0.15, 0]); // to the side, and then 2 cm ahead
    expect(take.get().does).toBe('walk');
    take.hold();
    expect(await until(() => take.get().ended !== '')).toBe(true);
    line.sent = [];
    await pass(1000);
    expect(line.sent.filter((m) => m.t === 'wish' && m.velocity?.some(Boolean))).toEqual([]);
  });
  const held = async () => {
    things([{ kind: 'block', at: [0.22, 0] }]);
    await looks();
    await presses('red');
    expect(c.press('take-hold', 'finger')).toBe(true);
    expect(await until(() => take.get().step === 'down')).toBe(true);
    await pass(300);
  };
  const stands = async () => {
    await pass(600);
    const was = [...line.robot.commanded];
    await pass(2000);
    expect(line.robot.commanded).toEqual(was);
    expect(take.get().held).toBe(false);
    expect(line.live.view.motion).toBeNull();
  };
  it.each<[string, () => unknown]>([
    ['the button coming up', () => c.letGo('take-hold', 'finger')],
    ['the finger gone', () => c.lift('finger')],
    ['STOP, a hidden tab or another screen', () => c.letGoAll()],
    ['another control', () => { c.press('arm-up', 'key'); c.letGo('arm-up', 'key', false); }],
    ['a second finger anywhere', () => take.second('another')],
    ['a picture that stands still', () => c.see(false, true)],
    ['a finger on a joystick', () => { c.hold('walk', 'thumb'); c.lift('thumb'); }],
    ['a lost connection', () => line.cut()],
  ])('ends a hold at once with %s, and it begins no more by itself', async (_, ends) => {
    await held();
    ends();
    if (take.get().held) await pass(1500); // a connection is found to be lost a little later
    await stands();
    c.letGo('take-hold', 'finger');
  }); // prettier-ignore
  it('goes to the view and back to the camera by one button, and ends with a stored position', async () => {
    c.go('take-view');
    expect(take.get().view).toBe(true);
    expect(await until(() => !take.get().goes)).toBe(true);
    await pass(600);
    c.go('take-view');
    expect(take.get().view).toBe(false);
    expect(c.get().pose).toBe('look_ahead');
    await pass(600);
    c.go('take-view');
    await pass(600);
    c.go('go-fold');
    expect(take.get().view).toBe(false);
  });
  it('hands over what it holds: a stored position, and the jaws open', async () => {
    const [block] = things([{ kind: 'block', at: [0.2, 0] }]);
    await looks();
    await presses('red');
    expect(await holds()).toBe('Holding');
    c.go('go-reach_forward');
    expect(await until(() => c.get().pose === '')).toBe(true);
    expect(block?.taken).toBe(true);
    expect(over()).toBeGreaterThan(0.2);
    c.go('grip-open');
    await pass(2500);
    expect(block?.taken).toBe(false);
  });
});
