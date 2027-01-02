// The gait of the robot, src/hexodus_robot/motion/legged.py, for the robot that is only a program: the same order of legs,
// ways of the feet, lift, stride and pace. Left out is what only a real robot needs: counted steps, the center of mass,
// plans that come late, and the check of each plan. tests/walks.json holds both to each other: whoever changes the gait
// runs tests/motion/test_walks.py, which says how to write that file anew. The names and numbers are those of legged.py.
type Vec = [number, number, number];
interface Leg {
  joints: string[];
  hip_at: Vec;
  lengths: number[];
  zero: Vec;
}
export interface GaitFile {
  rounds_per_second: number;
  joint: { name: string; limits: [number, number]; speed: number }[];
  pair_limit?: { joints: string[]; factors: number[]; max: number }[];
  leg: Leg[];
  body: {
    step_cycle?: number;
    max_speed?: { x: number; y: number; turn: number };
    pose?: { height?: [number, number] };
  };
}

const AIR = 0.36;
const [STROKE, LONG_STROKE] = [0.045, 0.07];
const SHARES = [0.15, 0.45] as const;
const LAG = 0.9;
const SHARE_RATE = 0.4;
const MORE_SHARES = [0.2, 0.25, 0.3, 0.35, 0.4, 0.45];
const LIFTS = [0.025, 0.018, 0.012];
const STRAY = 0.045;
const [SPLAY, LEAN] = [0.2, 0.17];
const [LANDING_RATE, LANDING_FIXED] = [0.06, 0.6];
const ACCELERATION = 0.8;
const SPEED_USED = 0.85;
const WALK_ROOM = 0.1;
const NOTHING = [0.002, 0.002, 0.01];
const ENDING = [[0.1, 0.7], [0.2, 0.4], [0.3, 0.1], [0.4, 0]] as const; // prettier-ignore
const PARTS = [1, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 0.1];

interface Stance {
  feet: Vec[];
  velocity: Vec;
  landing: [number, number][];
  phase: number;
  share: number;
  skips: boolean[];
}
interface Fit {
  of: string;
  speed: Vec;
  lift: number;
  least: number;
}
const clip = (v: number, low: number, high: number) => Math.min(Math.max(v, low), high);
const one = (v: number) => ((v % 1) + 1) % 1;

export class Gait {
  velocity: Vec = [0, 0, 0];
  private stance: Stance | undefined;
  private feet: Vec[] = [];
  /** the angles of the rounds in which it comes to rest */
  private ending: { at: number[]; velocity: Vec }[] = [];
  private fitted: Fit | undefined;
  private readonly file: GaitFile;
  private readonly dt: number;
  private readonly order: [number, number][];
  private readonly middle: [number, number][];
  private readonly slowest: number;
  /** the smallest share for the present wish */
  private least: number;

  constructor(file: GaitFile) {
    this.file = file;
    this.dt = 1 / file.rounds_per_second;
    this.slowest = this.least = Math.max(SHARES[0], AIR / (file.body.step_cycle ?? 1));
    const side = (leg: Leg) => Math.sign(leg.hip_at[1]);
    this.order = file.leg.map((leg) => [
      file.leg.filter((l) => side(l) === side(leg) && l.hip_at[0] < leg.hip_at[0]).length,
      side(leg) > 0 ? 0 : 0.5,
    ]);
    const [low, high] = file.body.pose?.height ?? [0, 0];
    this.middle = file.leg.map((leg) => {
      const [l0 = 0, l1 = 0, l2 = 0] = leg.lengths;
      const rise = Math.asin(clip((l2 * Math.cos(LEAN) - (low + high) / 2) / l1, -1, 1));
      const reach = l0 + l1 * Math.cos(rise) + l2 * Math.sin(LEAN);
      const way = leg.zero[0] + clip((side(leg) * Math.PI) / 2 - leg.zero[0], -SPLAY, SPLAY);
      return [reach * Math.cos(way) + leg.hip_at[0], reach * Math.sin(way) + leg.hip_at[1]];
    });
  }

  /** It walks, or its last feet are on their way down. */
  get walks(): boolean {
    return this.stance !== undefined || this.ending.length > 0;
  }
  /** All feet stand where these angles have them, three for each leg, under a level body. Returns its height. */
  reset(angles: number[]): number {
    const feet = this.file.leg.map((leg, i): Vec => {
      const [a = 0, b = 0, c = 0] = angles.slice(3 * i, 3 * i + 3);
      const [l0 = 0, l1 = 0, l2 = 0] = leg.lengths;
      const [way, upper, lower] = [leg.zero[0] + a, leg.zero[1] + b, leg.zero[2] + b + c];
      const reach = l0 + l1 * Math.cos(upper) + l2 * Math.cos(lower);
      return [leg.hip_at[0] + reach * Math.cos(way), leg.hip_at[1] + reach * Math.sin(way), leg.hip_at[2] + l1 * Math.sin(upper) + l2 * Math.sin(lower)];
    }); // prettier-ignore
    this.feet = feet.map(([x, y]) => [x, y, 0]);
    this.stance = undefined;
    this.ending = [];
    this.velocity = [0, 0, 0];
    return -Math.min(...feet.map((p) => p[2]));
  }
  /** The angles of the next round, three for each leg; NaN where a foot is out of reach. pose: height, roll, pitch. */
  next(wish: readonly number[], pose: Vec): number[] {
    const asked = wish.map((v, k) => (Math.abs(v) < (NOTHING[k] ?? 0) ? 0 : v)) as Vec;
    if (this.stance && !asked.some(Boolean)) this.end(this.stance, pose);
    const down = this.ending.shift();
    if (down) {
      this.velocity = down.velocity;
      return down.at;
    }
    if (!asked.some(Boolean)) return this.angles(this.feet, pose);
    const { speed, lift, least } = this.fit(asked, pose);
    this.least = least;
    this.lift = lift;
    this.goal = speed;
    this.stance = this.step(this.stance ?? this.begin(speed), speed, lift);
    ({ feet: this.feet, velocity: this.velocity } = this.stance);
    return this.angles(this.feet, pose);
  }
  private lift = 0;
  private goal: Vec = [0, 0, 0];

  /** One round more as before, then the body stops and lifted feet go straight down. */
  private end(was: Stance, pose: Vec): void {
    const last = this.step(was, this.goal, this.lift);
    const times = ENDING.map(([t], i) => Math.max(i + 1, Math.round(t / this.dt)));
    const slow = times[0] ?? 1;
    const [x, y, turn] = last.velocity.map((v) => (v * slow * this.dt) / 2) as Vec;
    const [c, s] = [Math.cos(turn), Math.sin(turn)];
    let from = this.angles(last.feet, pose);
    let begun = 0;
    this.ending = [{ at: from, velocity: last.velocity }];
    ENDING.forEach(([, left], i) => {
      this.feet = last.feet.map(([px, py, z]) => [c * (px - x) + s * (py - y), c * (py - y) - s * (px - x), z * left]);
      const to = this.angles(this.feet, pose);
      const over = times[i] ?? 0;
      for (let n = begun + 1; n <= over; n++) {
        const [start, part] = [from, (n - begun) / (over - begun)];
        const velocity = last.velocity.map((v) => (n <= slow ? v / 2 : 0)) as Vec;
        this.ending.push({ at: to.map((v, k) => (start[k] ?? v) + part * (v - (start[k] ?? v))), velocity });
      }
      [from, begun] = [to, over];
    });
    this.stance = undefined;
  }

  private begin(goal: Vec): Stance {
    const share = this.share(this.fastest(goal));
    const begins = this.order.map(([rank, half]) => (rank * share) / LAG + half);
    const speeds = this.speeds(goal);
    const away = this.feet.map(
      ([x, y], i) => [x - (this.middle[i]?.[0] ?? 0), y - (this.middle[i]?.[1] ?? 0)] as const,
    );
    const worst = begins.map((first) => {
      const waits = begins.map((b) => (one(b - first) > 1 - 1e-9 ? 0 : one(b - first)));
      const behind = away.map(([x, y], i) => Math.hypot(x - ((speeds[i]?.[0] ?? 0) * (waits[i] ?? 0) * AIR) / share, y - ((speeds[i]?.[1] ?? 0) * (waits[i] ?? 0) * AIR) / share));
      return Math.max(...behind) + Math.max(...away.map(([x, y], i) => Math.hypot(x, y) * (waits[i] ?? 0))) / 10;
    }); // prettier-ignore
    const phase = one((begins[worst.indexOf(Math.min(...worst))] ?? 0) - 1e-9);
    const skips = begins.map((b) => one(phase - b) < share);
    return { feet: this.feet, velocity: [0, 0, 0], landing: this.feet.map(([x, y]) => [x, y]), phase, share, skips };
  }

  private step(was: Stance, goal: Vec, lift: number): Stance {
    const { dt } = this;
    const asked = this.fastest(goal);
    const most = SHARE_RATE * dt;
    const share = clip(this.share(asked), was.share * (1 - most), was.share * (1 + most));
    const turned = (share / AIR) * dt + Math.min(0, (2 * (share - was.share)) / LAG);
    const cycle = AIR / share;
    const legs = this.order.map(([rank, half], i) => {
      const before = one(was.phase - (rank * was.share) / LAG - half);
      const after = before + turned - (rank * (share - was.share)) / LAG;
      const [lifts, flew] = [after >= 1, before < was.share && !was.skips[i]];
      return { before, after, lifts, flew, flies: lifts || (flew && after < share) };
    });

    const aim = goal.map((v) => v * Math.min(1, speedAt(share) / Math.max(asked, 1e-9))) as Vec;
    const aims = this.speeds(aim);
    let part = 1;
    legs.forEach(({ flies, after }, i) => {
      const [[x, y], [mx, my], [ax, ay]] = [was.feet[i] ?? [0, 0], this.middle[i] ?? [0, 0], aims[i] ?? [0, 0]];
      const left = (1 - after) * cycle;
      if (!flies) part = Math.min(part, longest(x - mx, y - my, ax * left, ay * left));
    });
    const change = aim.map((v, k) => v * part - (was.velocity[k] ?? 0)) as Vec;
    const around = Math.max(...this.middle.map(([x, y]) => Math.hypot(x, y)));
    const size = Math.max(Math.hypot(change[0], change[1]), Math.abs(change[2]) * around);
    const gain = Math.min(1, (ACCELERATION * dt) / Math.max(size, 1e-9));
    const velocity = was.velocity.map((v, k) => v + (change[k] ?? 0) * gain) as Vec;

    const [wx, wy, turn] = velocity.map((v) => v * dt) as Vec;
    const [c, s] = [Math.cos(turn), Math.sin(turn)];
    const back = (x: number, y: number) => [c * (x - wx) + s * (y - wy), c * (y - wy) - s * (x - wx)] as [number, number];
    const speeds = this.speeds(velocity);
    const landing: [number, number][] = [];
    const feet = legs.map(({ before, after, lifts, flew }, i): Vec => {
      const old = was.feet[i] ?? [0, 0, 0];
      let [x, y] = back(old[0], old[1]);
      let [, , z] = old;
      let [lx, ly] = back(...(was.landing[i] ?? [0, 0]));
      const s0 = lifts ? 0 : before / was.share;
      const s1 = Math.min((lifts ? after - 1 : after) / share, 1);
      const [inAir, onFloor] = [(1 - s1) * AIR, ((1 - share) * cycle) / 2];
      const best = (k: 0 | 1) => (this.middle[i]?.[k] ?? 0) + (speeds[i]?.[k] ?? 0) * inAir + (aims[i]?.[k] ?? 0) * onFloor;
      const [bx, by] = [best(0) - lx, best(1) - ly];
      const rate = s1 < LANDING_FIXED ? LANDING_RATE * dt : 0;
      const near = lifts ? 1 : Math.min(rate / Math.max(Math.hypot(bx, by), 1e-9), 1);
      [lx, ly] = [lx + bx * near, ly + by * near];
      if (lifts || flew) {
        const done = 1 - (1 - across(s1)) / Math.max(1 - across(s0), 1e-12);
        [x, y] = [x + (lx - x) * done, y + (ly - y) * done];
        z = Math.max(lift * up(s1) + ((z - lift * up(s0)) * (1 - s1)) / Math.max(1 - s0, 1e-12), 0);
      }
      landing.push([lx, ly]);
      return [x, y, z];
    });
    const skips = legs.map(({ after, lifts }, i) => !!was.skips[i] && (lifts ? after - 1 : after) < share);
    return { feet, velocity, landing, phase: one(was.phase + turned), share, skips };
  } // prettier-ignore

  /** The fastest walk in this direction that the legs can do in this pose, how high the feet lift, and the least share
   * for that. */
  private fit(wish: Vec, pose: Vec): Fit {
    const of = [...wish, ...pose].join();
    if (this.fitted?.of === of) return this.fitted;
    const { x = 1, y = 1, turn = 1 } = this.file.body.max_speed ?? {};
    const over = Math.max(1, Math.hypot(wish[0] / x, wish[1] / y, wish[2] / turn));
    const slower = Math.min(1, speedAt(SHARES[1]) / Math.max(this.fastest(wish) / over, 1e-9)) / over;
    const at = (part: number) => wish.map((v) => v * slower * part) as Vec;
    const least = this.slowest;
    for (const part of PARTS) {
      const speed = at(part);
      const share = shareAt(this.fastest(speed), least);
      const lift = LIFTS.find((high) => this.cycleFits(speed, share, high, pose));
      if (lift === undefined) continue;
      // shorter steps, more often: the knees have time to lift higher
      for (const high of LIFTS.filter((l) => l > lift))
        for (const more of MORE_SHARES.filter((m) => m > share + 1e-9))
          if (this.cycleFits(speed, more, high, pose)) return (this.fitted = { of, speed, lift: high, least: more });
      return (this.fitted = { of, speed, lift, least });
    }
    return (this.fitted = { of, speed: [0, 0, 0], lift: LIFTS.at(-1) ?? 0, least });
  }
  /** Does a whole steady cycle stay inside limits and speeds of the joints? */
  private cycleFits(speed: Vec, share: number, lift: number, pose: Vec): boolean {
    const [speeds, { file }] = [this.speeds(speed), this];
    const floor = (AIR * (1 - share)) / share;
    const joints = file.leg.flatMap((leg) => leg.joints.map((name) => file.joint.find((j) => j.name === name)));
    const rows = Array.from({ length: 13 }, (_, n) => {
      const along = across(n / 12) * (AIR + floor) - (n / 12) * AIR - floor / 2;
      return this.angles(this.middle.map(([x, y], i) => [x + along * (speeds[i]?.[0] ?? 0), y + along * (speeds[i]?.[1] ?? 0), lift * up(n / 12)]), pose);
    }); // prettier-ignore
    const single = rows.every((row, n) =>
      row.every((v, k) => {
        const { limits: [low, high] = [0, 0], speed: most = 0 } = joints[k] ?? {};
        const slow = n === 0 || Math.abs(v - (rows[n - 1]?.[k] ?? 0)) < (most * SPEED_USED * AIR) / 12;
        return v > low + WALK_ROOM && v < high - WALK_ROOM && slow;
      }),
    );
    const worst = (name: string, factor: number) => Math.max(...rows.map((row) => factor * (row[joints.findIndex((j) => j?.name === name)] ?? 0)));
    return single && (file.pair_limit ?? []).every((pair) => pair.joints.reduce((sum, name, n) => sum + worst(name, pair.factors[n] ?? 0), 0) < pair.max - WALK_ROOM);
  } // prettier-ignore

  private speeds = ([ahead, aside, turn]: Vec) =>
    this.middle.map(([x, y]) => [ahead - turn * y, aside + turn * x] as const);
  private fastest = (velocity: Vec) => Math.max(...this.speeds(velocity).map(([x, y]) => Math.hypot(x, y)));
  private share = (speed: number) => shareAt(speed, this.least);

  /** Angles for feet over a level floor: geometry.py, into_body() and Legs.angles(). */
  private angles(feet: Vec[], [height, roll, pitch]: Vec): number[] {
    const [cr, sr, cp, sp] = [Math.cos(roll), Math.sin(roll), Math.cos(pitch), Math.sin(pitch)];
    return feet.flatMap(([fx, fy, floor], i) => {
      const leg = this.file.leg[i];
      if (!leg) return [];
      const [fz, [hx, hy, hz], [l0 = 0, l1 = 0, l2 = 0]] = [floor - height, leg.hip_at, leg.lengths];
      const x = fx * cp - fz * sp - hx;
      const y = fx * sp * sr + fy * cr + fz * cp * sr - hy;
      const z = fx * sp * cr - fy * sr + fz * cp * cr - hz;
      const out = Math.hypot(x, y) - l0;
      const square = out * out + z * z;
      const upper = Math.atan2(z, out) + Math.acos((square + l1 * l1 - l2 * l2) / (2 * l1 * Math.sqrt(square)));
      const knee = Math.acos((l1 * l1 + l2 * l2 - square) / (2 * l1 * l2));
      const angles = [Math.atan2(y, x) - leg.zero[0], upper - leg.zero[1], knee - leg.zero[2] - Math.PI + leg.zero[1]];
      return angles.map((a) => a - 2 * Math.PI * Math.floor(a / (2 * Math.PI) + 0.5));
    });
  }
}
const shareAt = (speed: number, least: number) => clip((speed * AIR) / (STROKE + speed * AIR), least, SHARES[1]);
const speedAt = (share: number) => (LONG_STROKE * share) / ((1 - share) * AIR);
function longest(x: number, y: number, bx: number, by: number): number {
  const square = bx * bx + by * by;
  if (square <= 1e-9) return 1;
  const along = x * bx + y * by;
  const room = Math.max(STRAY ** 2 - x * x - y * y, 0);
  return clip((along + Math.sqrt(along ** 2 + square * room)) / square, 0, 1);
}
function even(s: number, edge: number): number {
  const top = 1 / (1 - edge);
  if (s < edge) return (top * s * s) / (2 * edge);
  return s > 1 - edge ? 1 - (top * (1 - s) ** 2) / (2 * edge) : top * (s - edge / 2);
}
const across = (s: number) => even(Math.min(s / 0.95, 1), 0.12);
const up = (s: number) => even(1 - Math.abs(2 * s - 1), 0.15);
