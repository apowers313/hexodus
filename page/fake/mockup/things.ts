// What lies on the floor of the mockup: boxes that the gripper can take (a block, a pen) and a cup that stays where it is.
// The hand cannot pass through any of them: a servo that would bring it into one stays where it was, as against a real thing.
// No other physics: nothing is pushed or knocked over, and what is let go of lies flat below where it was, in the cup if it
// was over the cup.
import { DEG } from '../../src/robot/hand.ts';
import { inward, mul, outward, place, type Place, rolled, type Turn, type Vec } from '../../src/robot/shape.ts';
import type { Block } from '../block.ts';
import type { FakeRobot } from '../robot.ts';
import { inRoom, type Thing as Seen } from '../room.ts';

const WIDEST = 0.027; // from the middle to each jaw when they are open, by the robot's drawing
/** The angle at which the jaws of the ROSpider are so far from their middle, by its drawing: each swings on a bar of 30 mm. */
const angleOf = (apart: number) => Math.asin(Math.min(1, (apart + 0.0013) / 0.03)) - 0.54;
const back = (t: Turn): Turn => [0, 1, 2].map((k) => t.map((row) => row[k as 0 | 1 | 2])) as Turn;
const SKIN = 0.0015; // meters that two things may seem to be inside each other: jaws that hold are at the thing's sides
const GRID = 0.007;

type Color = [number, number, number];
export interface Box extends Place {
  half: Vec;
}
/** Points all through a box, in its own axes: no farther apart than the thinnest thing here is thick. */
const pointsOf = (half: Vec): Vec[] => {
  const line = (h: number) => {
    const n = Math.max(1, Math.ceil((2 * h) / GRID));
    return Array.from({ length: n + 1 }, (_, i) => -h + (2 * h * i) / n);
  };
  const [xs, ys, zs] = half.map(line) as [number[], number[], number[]];
  return xs.flatMap((x) => ys.flatMap((y) => zs.map((z): Vec => [x, y, z])));
};
const inside = (box: Box, p: Vec) => inward(box, p).every((v, k) => Math.abs(v) < (box.half[k] ?? 0) - SKIN);
/** Some point of one is inside the other. */
export function meet(a: Box, b: Box): boolean {
  const reach = (box: Box) => Math.hypot(...box.half);
  if (Math.hypot(...a.at.map((v, k) => v - (b.at[k] ?? 0))) > reach(a) + reach(b)) return false;
  return (
    pointsOf(a.half).some((p) => inside(b, outward(a, p))) || pointsOf(b.half).some((p) => inside(a, outward(b, p)))
  );
}

/** A box on the floor. It has the three things that the fake robot asks of what its gripper takes: place, follow, taken. */
export class Thing {
  /** in the axes of the room, as everything here */
  place: Place;
  half: Vec;
  readonly color: Color;
  /** it stays where it is: a wall of the cup */
  readonly fixed: boolean;
  private held: Place | undefined; // in the axes of the jaws
  /** where what is let go of comes to lie: the height of what is under this place */
  under: (x: number, y: number) => number = () => 0;
  /** `turn`: radians, counterclockwise from above. `z`: how high its underside is. */
  constructor(x: number, y: number, half: Vec, color: Color, turn = 0, fixed = false, z = 0) {
    this.place = { at: [x, y, z + half[2]], turn: rolled([0, 0, turn]) };
    this.half = half;
    this.color = color;
    this.fixed = fixed;
  }
  /**
   * The hand is here now, with its jaws at this angle. `tip`: the point between them, z along the hand, y from jaw to jaw.
   * Gives the angle beyond which they cannot close, while the thing is between them.
   */
  follow(tip: Place, jaws: number): number | undefined {
    if (this.fixed) return undefined;
    const own = mul(back(tip.turn), this.held ? mul(tip.turn, this.held.turn) : this.place.turn);
    const wide = (k: 0 | 1 | 2) => this.half.reduce((sum, h, n) => sum + h * Math.abs(own[k][n] ?? 0), 0);
    const [along, across, deep] = [wide(0), wide(1), wide(2)];
    const stop = angleOf(across);
    if (this.held) {
      if (jaws < stop + 0.03) {
        this.place = { at: outward(tip, this.held.at), turn: mul(tip.turn, this.held.turn) };
        return stop;
      }
      // let go of: it lies flat, turned as it was seen from above
      const [x, y] = this.place.at;
      const { turn } = this.place;
      // the axis of its longest side says how it is turned
      const k = this.half.indexOf(Math.max(...this.half));
      const yaw = Math.atan2(turn[1][k] ?? 0, turn[0][k] ?? 1) - (k === 1 ? Math.PI / 2 : 0);
      const flat = [...this.half].sort((a, b) => b - a) as Vec; // longest along x, thinnest up
      this.place = { at: [x, y, this.under(x, y) + flat[2]], turn: rolled([0, 0, yaw]) };
      this.half = flat;
      this.held = undefined;
      return undefined;
    }
    const at: Vec = inward(tip, this.place.at);
    // between the jaws: not wider than they open, under their faces, and within their length
    const between =
      Math.abs(at[1]) + across < WIDEST &&
      Math.abs(at[0]) < Math.max(0.018, along - 0.006) &&
      at[2] - deep < 0.024 &&
      at[2] + deep > -0.01;
    if (!between || jaws < stop - 0.1) return undefined; // jaws that were closed before do not reach around it
    if (jaws <= stop) this.held = { at: [at[0], 0, at[2]], turn: own }; // closing, they bring it to their middle
    return stop;
  }
  get taken() {
    return this.held !== undefined;
  }
  get box(): Box {
    return { ...this.place, half: this.half };
  }
  get seen(): Seen {
    return { ...this.place, half: this.half, color: this.color };
  }
}

const WOOD: Color = [0.85, 0.3, 0.12];
const PEN: Color = [0.1, 0.25, 0.75];
const CUP: Color = [0.93, 0.93, 0.9];
export const block = (x: number, y: number, turn = 0, side = 0.04, high = side) =>
  new Thing(x, y, [side / 2, side / 2, high / 2], WOOD, turn);
/** A thick marker pen, 140 mm long and 18 mm thick: the closed jaws end 8 mm over the floor. */
export const pen = (x: number, y: number, turn = 0) => new Thing(x, y, [0.07, 0.009, 0.009], PEN, turn);
/** A square cup, 70 mm high and 84 mm wide outside: four walls and a bottom, and the height of its bottom inside. */
export function cup(x: number, y: number): { parts: Thing[]; under: (px: number, py: number) => number | undefined } {
  const [out, wall, high, floor] = [0.042, 0.003, 0.07, 0.004];
  const sides: [number, number, Vec][] = [
    [out - wall, 0, [wall, out, high / 2]],
    [wall - out, 0, [wall, out, high / 2]],
    [0, out - wall, [out, wall, high / 2]],
    [0, wall - out, [out, wall, high / 2]],
  ];
  const parts = [
    ...sides.map(([dx, dy, half]) => new Thing(x + dx, y + dy, half, CUP, 0, true)),
    new Thing(x, y, [out, out, floor / 2], [0.8, 0.8, 0.77], 0, true),
  ];
  const into = out - 2 * wall;
  return { parts, under: (px, py) => (Math.abs(px - x) < into && Math.abs(py - y) < into ? floor : undefined) };
}

/** Meters ahead of the robot and to its left; `turn`: degrees from lying across, counterclockwise from above. */
export interface Laid {
  kind: 'block' | 'pen' | 'cup';
  at: [ahead: number, left: number];
  turn?: number;
  /** meters, of a block: 0.04 when nothing is said */
  side?: number;
  /** the same, and as high as it is wide */
  high?: number;
}
/**
 * Lays things on the floor before a fake robot. Its jaws cannot pass through them, its camera sees them, and what it lets go
 * of over a cup lies in the cup. Gives the things that can be taken.
 */
export function lay(fake: FakeRobot, list: Laid[]): Thing[] {
  const { info, looks: shape } = fake;
  const cups = list.filter((t) => t.kind === 'cup').map(({ at: [ahead, left] }) => cup(-left, ahead));
  const loose = list.flatMap(({ kind, at: [ahead, left], turn = 0, side, high }): Thing[] =>
    kind === 'cup'
      ? []
      : [kind === 'pen' ? pen(-left, ahead, turn * DEG) : block(-left, ahead, turn * DEG, side, high)],
  );
  for (const thing of loose) thing.under = (x, y) => cups.map((c) => c.under(x, y)).find((h) => h !== undefined) ?? 0;
  const things = [...loose, ...cups.flatMap((c) => c.parts)];
  if (!things.length) return loose;
  fake.blocks = loose as unknown as Block[];
  const jaws = (): Box[] => {
    const places = place(shape, Object.fromEntries(info.joints.map((j, i) => [j.name, fake.measured[i] ?? 0])));
    return shape.solids.flatMap(({ link, at, half }) => {
      const to = /^(gripper|limb_roll)/.test(link) && places.get(link); // with the palm
      return to ? [{ ...inRoom(fake.stand, { at: outward(to, at), turn: to.turn }), half }] : [];
    });
  };
  fake.things = () => [
    ...jaws().map((box) => ({ ...box, color: [0.55, 0.57, 0.6] as Color })),
    ...things.map((t) => t.seen),
  ];
  const touching = () => {
    const moving = [...jaws(), ...loose.filter((t) => t.taken).map((t) => t.box)];
    return things.some((t) => !t.taken && moving.some((box) => meet(box, t.box)));
  };
  const jaw = info.joints.findIndex((j) => j.opening);
  const direct = info.joints.flatMap((j, i) => (j.direct ? [i] : []));
  const own = fake as unknown as { grasp: () => void; serve: () => void };
  const [serve, follow] = [own.serve.bind(fake), own.grasp.bind(fake)];
  // before the servos are read, so that the robot reports what is so
  own.serve = () => {
    const before = direct.map((i) => fake.measured[i] ?? null);
    serve();
    if (!touching()) return;
    // against a thing a servo stays where it was, whatever it is ordered to be; what it holds stays with it
    const closing = fake.measured[jaw] ?? null;
    direct.forEach((i, k) => (fake.measured[i] = before[k] ?? null));
    // jaws that a thing stops hold it, also where they touch it a little before its sides should be reached
    fake.measured[jaw] = closing;
    follow();
    if (fake.gripped) return;
    fake.measured[jaw] = before[direct.indexOf(jaw)] ?? null;
    follow();
  };
  return loose;
}
