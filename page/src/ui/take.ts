// Taking a thing from the floor: a mark on the floor says where the jaws will close, and one button, held, does the rest.
// The hand goes over the mark, down the line that it points along, closes, and comes back up; let go, it stops at once.
// With something in the jaws the same button puts it down at the mark. A mark out of reach is walked to, by the same button.
// No drawing here: the page says where the mark is and whether the button is down, and asks what to show.
import type { RobotInfo } from '../contract/http.ts';
import type { Lens } from '../contract/sensors.out.ts';
import {
  type Angles,
  type Around,
  arc,
  between,
  chain,
  DEG,
  type Descent,
  descent,
  type Hand,
  mix,
  OUT,
  postureAt,
} from '../robot/hand.ts';
import { measured } from '../robot/moves.ts';
import { inward, outward, type Place, type Vec } from '../robot/shape.ts';
import type { Controls, Drag } from './controls.ts';
import { type Camera, looking, type Posture } from './looking.ts';
import { type Picture, type Thing, thingAt } from './thing.ts';

/** The way down; `deep`: how far down it could go, where it ends higher for a high thing. */
type Way = Descent & { deep?: Descent['low'] | undefined };
/** What a hold of the button does now. */
export type Does = 'take' | 'put' | 'lift' | 'walk' | 'look' | '';
export type Step = '' | 'walk' | 'over' | 'down' | 'close' | 'open' | 'up';
export interface Taking {
  /** where the jaws will close: a place on the floor, in the axes of the body */
  at: Vec | undefined;
  /** somebody put the mark there; else it is where the hand points */
  set: boolean;
  does: Does;
  /** why the button does nothing, or walks */
  why: string;
  /** what goes on while the button is down */
  step: Step;
  /** what the last hold ended with */
  ended: string;
  /** the arm is on its way to where it looks at the floor */
  goes: boolean;
  /** the floor is looked at, to take something from it: the page shows the mark and the button */
  view: boolean;
  /** the button is down */
  held: boolean;
}

export const HOVER = 0.15; // meters over the floor from which the hand looks at it, and to which it brings what it took
const HOME: Vec = [0.23, 0, 0]; // the middle of what it can reach, also under a body that stands low: a walk brings the mark there
export const JAWS = 0.03; // meters over the floor of the middle between the jaws when they are down
export const BY_TAKE = 'take'; // the name under which it holds the arm and the legs
const THERE = 0.004;
// A servo that carries weight gives way: the elbow was measured 0.038 rad from its target. How far each does is measured where
// the hand stands still over the place, and it is led so much farther. An arm that then stands still so near its end has
// arrived: on the way down the sag changes a little.
const NEARLY = 0.013;
const MOST = 0.15; // radians: what stands farther from its order does not sag, something holds it
// Meters over the floor of what a finger means: the middle of the thing it presses, not the floor behind that. Most things
// taken are 2 to 5 cm high. What is put down goes onto a free place, where this matters little, or into a box or a cup.
const MIDDLE = { take: 0.02, put: 0.045 };
const STALLED = 5; // reports of the robot in which the arm came no nearer though it was led: something is in its way
const UNHEARD = 5; // a report counts so many times less while the robot has not been told yet where the arm is led
// How far open jaws are led that close. Only another angle is a new order for the robot: to press once more on what has settled
// between them they are then led all the way.
const ALMOST = 0.01;
const EDGE = 0.005; // meters of a high thing that may stand above the middle of the jaws
const STILL = 0.01; // radians, of all joints together, that arm and jaws must come nearer to where they are led to count as moving
const HELD = 'Holding';
const NOTHING = 'Nothing taken. Press on it again';
const PRESS = { take: 'Press on the thing', put: 'Press where it goes' }; // nobody has chosen a place yet
const UNSURE = 'Look whether it was taken'; // something keeps the jaws open, and the robot does not say that it holds
const CLOSER = 'Check the mark';
const AIM = 'The hand does not point at the floor';
// What is known is that the jaws opened. Where the thing lies now nobody has measured.
const PUT = 'Gripper opened. Check where it lies';
const STUCK = 'The gripper did not open';
const TOUCH = 'The hand touched something';
const EARLY = 'Touched something. Opened just above it';
// Meters that what is held goes back up from what it touched, the rim of a cup or a thing, so that the jaws are free to open.
const CLEAR = 0.01;

/** Where a point of the body is in the camera's picture; undefined behind the camera. */
export function seenAt(seat: Place, lens: Lens, p: Vec): [number, number] | undefined {
  const [x, y, z] = inward(seat, p);
  return z < 0.02 ? undefined : [(lens.fx * x) / z + lens.cx, (lens.fy * y) / z + lens.cy];
}
/** The place on the floor that a point of the camera's picture shows, in the axes of the body; nothing beyond `most` meters. */
export function floorAt(seat: Place, height: (p: Vec) => number, lens: Lens, u: number, v: number, most = 0.8): Vec | undefined {
  const ray: Vec = [(u - lens.cx) / lens.fx, (v - lens.cy) / lens.fy, 1];
  const [from, to] = [seat.at, outward(seat, ray)];
  const falls = height(from) - height(to);
  const far = height(from) / falls;
  if (falls < 0.05 || far * Math.hypot(...ray) > most) return undefined;
  return from.map((p, k) => p + ((to[k] ?? 0) - p) * far) as Vec;
} // prettier-ignore

export class Take {
  shown: Taking = {
    at: undefined,
    set: false,
    does: '',
    why: '',
    step: '',
    ended: '',
    goes: false,
    view: false,
    held: false,
  };
  private readonly controls: Controls;
  private readonly hand: Hand | undefined;
  private readonly info: RobotInfo;
  /** the mark that somebody put, as a place in the room by what the robot says it has walked */
  private mark: [number, number] | undefined;
  private view = false;
  private held = false;
  /** what holds the button: a finger, the mouse or its key */
  private from = '';
  /** the hold has done what it does: the button must come up before it does anything again */
  private spent = false;
  private step: Step = '';
  private plan: Way | undefined;
  /** the wrist as it shall be turned over the mark: the jaws stand on the floor as they did before the arm swung there */
  private roll: number | undefined;
  private puts = false;
  private touched = false;
  /** the jaws were closed a second time, because the robot did not say that it holds what keeps them open */
  private again = false;
  /** by its last report the robot held what the jaws have closed on */
  private caught = false;
  private ended = '';
  private goes = false;
  /** where arm and jaws were when they last came nearer to where they are led, and how many reports of the robot ago */
  private was: Angles = {};
  private stalls = 0;
  /** where the robot had been told to bring the arm by its last report */
  private told: Angles = {};
  /** how far each tilting joint stands from its order because it gives way, and whether that was measured for this plan */
  private sags: Angles = {};
  private steady = false;
  private sunk: Around | undefined;
  private walks = '';
  /** what was going on when the button came up: the next hold goes on with that */
  private rest: Step = '';
  /** how the jaws shall stand on the floor at the mark: the wrist less the turn of the arm; undefined as they stand now */
  private across: number | undefined;
  /** how high the thing at the mark is, where the picture told it */
  private tall = 0;
  /** how high the jaws were over the floor when they took what they hold */
  private hangs = 0;
  /** the button that is down brings the hand back to where it looks at the floor */
  private looks = false;
  private camera: Camera | undefined;
  /** where the hand is on its way to, to look at the floor */
  private aim: Posture | undefined;
  /** The hand is there. Nobody has chosen a place, and so there is nothing to take yet. */
  private looked = false;
  /** A place was chosen: somebody led the hand there, or it has just been at work there. Else it points nowhere that counts. */
  private chosen = false;
  /** where the hand pointed, and how the wrist was turned, when nobody moved it by hand */
  private pointed: { at: Vec | undefined; roll: number } = { at: undefined, roll: 0 };
  private walked = { side: false, ahead: false };
  private reported: unknown;
  private outline: { key: string; line: Vec[] } | undefined;

  constructor(controls: Controls, info: RobotInfo) {
    this.controls = controls;
    this.hand = controls.hand;
    this.info = info;
  }
  readonly get = () => this.shown;

  // ---------------------------------------------------------------- where things are

  private get state() {
    return this.controls.robot.view.state;
  }
  private get gripped() {
    return !!this.state?.gripped;
  }
  /** Where the servos say they are; a servo that says nothing counts as where it was sent. */
  private measured(): Angles | undefined {
    const q = this.controls.angles();
    return q && { ...q, ...measured(this.info, this.state) };
  }
  /** Body and feet with the legs as they give way. What trembles by less than a millimeter is at rest. */
  private around(): Around | undefined {
    const now = this.controls.sunkNow();
    const [a, b] = [this.sunk?.body, now?.body];
    if (!a || !b || Math.abs(a.height - b.height) > 0.001 || Math.abs(a.roll - b.roll) + Math.abs(a.pitch - b.pitch) > DEG / 4)
      this.sunk = now;
    return this.sunk;
  } // prettier-ignore
  private plus(q: Angles, way: 1 | -1): Angles {
    return { ...q, ...Object.fromEntries(Object.entries(this.sags).map(([n, by]) => [n, (q[n] ?? 0) + way * by])) };
  }
  /** Where the arm stands when it is led to `q`. */
  private due = (q: Angles): Angles => this.plus(q, -1);
  /** Where the hand must be led so that it stands at this place, pointing along f. */
  private ordered(hand: Hand, q: Angles, { turn, f }: { turn: number; f: number }, { r, z }: Posture['top']) {
    const to = postureAt(hand, q, turn, r, z, f);
    if (!to) return { r, z, f };
    const led = chain(hand, this.plus(to, 1));
    return { r: led.tip.r, z: led.tip.z, f: f + led.f - chain(hand, to).f };
  }
  /** The arm stands still, and nothing is in its way: what is between order and report is its sag. False when that is too much. */
  private weighs(hand: Hand, q: Angles, is: Angles): boolean {
    const sags = Object.fromEntries(hand.tilts.map((n) => [n, (q[n] ?? 0) - (is[n] ?? 0)]));
    const some = Object.values(sags).every((by) => Math.abs(by) < MOST);
    if (some) this.sags = sags;
    return some;
  }
  /** The arm is moved by something else than this: a joystick, a key, a stored position. */
  private elsewhere(): boolean {
    const { on, thumbs } = this.controls.get();
    return on.some((id) => /^(arm|joint|go)-?/.test(id)) || thumbs.some((t) => t !== 'walk' && t !== 'turn');
  }
  /**
   * The wrist turned so that the jaws stand on the floor as they shall, when the arm has swung to `turn`. The jaws are
   * alike, so half a turn is as good where the wrist does not go that far.
   */
  private rollAt(q: Angles, turn: number): number | undefined {
    const { hand } = this;
    if (!hand?.roll) return undefined;
    const is = q[hand.roll] ?? 0;
    const limits = hand.limits[hand.roll] ?? [0, 0];
    const to = (this.across ?? is - (q[hand.yaw] ?? 0)) + turn;
    const free = [to, to + Math.PI, to - Math.PI].filter((a) => a === between(a, limits));
    return free.sort((a, b) => Math.abs(a - is) - Math.abs(b - is))[0] ?? between(to, limits);
  }
  /** The jaws at the mark shall stand as with the wrist turned to `roll` there. Nothing moves by that. */
  turnTo(roll: number) {
    const over = this.over();
    if (!over || !this.hand || !this.mark) return;
    this.across = roll - (over[this.hand.yaw] ?? 0);
    this.plan = this.roll = undefined;
    this.rest = '';
    this.show();
  }
  /** The camera on the hand, as the page sees through it; undefined while there is no picture. */
  sees(camera: Camera | undefined) {
    this.camera = camera;
  }
  /** How high over the floor the middle of what is pressed is taken to be, in meters. */
  rise = () => (this.gripped ? MIDDLE.put : MIDDLE.take);
  /**
   * A finger on this point of the camera's picture puts the mark there; false where it shows no floor. With the `picture`
   * the mark goes to the middle of the thing pressed, and the jaws along its sides, where its color tells it from the floor.
   */
  press(seat: Place | undefined, lens: Lens, u: number, v: number, picture?: Picture): boolean {
    const body = this.around()?.body;
    if (!seat || !body) return false;
    const floor = (u: number, v: number, high: number) => floorAt(seat, (p) => p[2] - this.floorZ(p[0], p[1]) - high, lens, u, v);
    const at = floor(u, v, this.rise());
    if (!at) return false;
    // what is held goes to where the finger is; to take a thing, a press anywhere on it means the whole of it
    const thing: Thing | undefined = picture && !this.gripped ? thingAt(picture, [u, v], floor, seat.at, at) : undefined;
    this.markAt(thing ? [...thing.at, this.floorZ(...thing.at)] : at);
    if (thing) {
      this.across = -thing.turn;
      this.tall = thing.high;
      this.show();
    }
    return true;
  } // prettier-ignore
  /** The arm as it will stand over the mark, for the drawing of the jaws there; undefined where it cannot stand. */
  over(): Angles | undefined {
    const q = this.controls.armNow();
    const { hand } = this;
    if (!q || !hand) return undefined;
    if (!this.mark) return this.chosen && this.pointsAt(q) ? q : undefined;
    const way = this.plan ?? this.way();
    if (typeof way === 'string') return undefined;
    const to = postureAt(hand, q, way.turn, way.top.r, way.top.z, way.f);
    return to && hand.roll ? { ...to, [hand.roll]: this.roll ?? this.rollAt(q, way.turn) ?? 0 } : to;
  }
  private floorZ(x: number, y: number): number {
    const body = this.around()?.body;
    return body ? -(body.height - x * Math.sin(body.pitch) + y * Math.sin(body.roll)) : 0;
  }
  /** A place in the axes of the body as a place in the room, and back. */
  private toRoom([x, y]: Vec): [number, number] {
    const [ahead, left, turn] = this.state?.moved ?? [0, 0, 0];
    const [c, s] = [Math.cos(turn), Math.sin(turn)];
    return [ahead + x * c - y * s, left + x * s + y * c];
  }
  private toBody([x, y]: [number, number]): Vec {
    const [ahead, left, turn] = this.state?.moved ?? [0, 0, 0];
    const [c, s] = [Math.cos(turn), Math.sin(turn)];
    const [dx, dy] = [x - ahead, y - left];
    const at: [number, number] = [dx * c + dy * s, -dx * s + dy * c];
    return [...at, this.floorZ(...at)];
  }
  /** Where the line that the hand points along meets the floor; undefined while it does not point at the floor. */
  pointsAt(q: Angles | undefined = this.controls.armNow()): Vec | undefined {
    const { hand } = this;
    if (!hand || !q || !this.around()) return undefined;
    const { tip, f } = chain(hand, this.due(q));
    if (Math.cos(f) > -0.5) return undefined;
    const yaw = q[hand.yaw] ?? 0;
    let at: Vec = [hand.x + tip.r * Math.cos(yaw), hand.y + tip.r * Math.sin(yaw), 0];
    // the floor may lean under a body that leans: twice is near enough
    for (let k = 0; k < 2; k++) {
      const r = tip.r + (tip.z - this.floorZ(at[0], at[1])) * -Math.tan(f);
      at = [hand.x + r * Math.cos(yaw), hand.y + r * Math.sin(yaw), 0];
    }
    return [at[0], at[1], this.floorZ(at[0], at[1])];
  }
  /** The mark: where somebody put it, else where the hand points. */
  at(): Vec | undefined {
    return this.mark ? this.toBody(this.mark) : this.chosen ? this.pointsAt() : undefined;
  }
  /** Puts the mark on a place of the floor, in the axes of the body; without one it is where the hand points again. */
  markAt(place: Vec | undefined) {
    this.mark = place && this.toRoom(place);
    this.tall = 0;
    if (!place) this.across = undefined;
    this.plan = this.roll = undefined;
    this.rest = '';
    this.ended = '';
    this.walked = { side: false, ahead: false };
    this.show();
  }
  /** The way down to the mark, or why there is none. */
  private way(): Way | string {
    const { hand } = this;
    const around = this.around();
    const q = this.controls.armNow();
    const at = this.at();
    if (!hand || !q) return 'No data';
    if (!around) return 'Stand up first';
    if (!at) return this.looked ? PRESS[this.gripped ? 'put' : 'take'] : AIM;
    const { tip, f } = chain(hand, this.due(q));
    // to a mark it goes as its arc has it, however it was stopped or tilted before: that is what the edge in the picture is of
    // with the wrist as it will be there: how far down the jaws may go depends on how they are turned
    if (this.mark) {
      const roll = this.rollAt(q, Math.atan2(at[1] - hand.y, at[0] - hand.x));
      const down = (x: number, y: number) =>
        descent(
          hand,
          roll === undefined ? q : { ...q, [hand.roll ?? '']: roll },
          [x, y, 0],
          around,
          HOVER,
          0,
          JAWS,
          this.gripped,
        );
      let plan = down(at[0], at[1]);
      if (typeof plan !== 'string' && this.hangs && this.gripped) {
        // the hand leans, and the middle of what hangs in it is that much farther out than the jaws
        const out = (this.hangs / 2) * Math.sin(plan.f);
        const over = down(at[0] - out * Math.cos(plan.turn), at[1] - out * Math.sin(plan.turn));
        if (typeof over !== 'string') plan = over;
      }
      if (typeof plan === 'string') return plan;
      // Of a high thing it takes the upper part: the pads are below the middle of the jaws, and farther down their bars and the
      // palm would press on it, and tip it or stop the arm. And it puts it down from as high as it took it.
      const { top, low } = plan;
      const high = this.gripped ? this.hangs : this.tall - EDGE;
      const up = between((at[2] + high - low.z) / (top.z - low.z), [0, 1]);
      return { ...plan, ...(up && { deep: low }), low: { r: mix(low.r, top.r, up), z: mix(low.z, top.z, up) } };
    }
    // where the hand points: down its own line from where it is
    const high = tip.z - this.floorZ(at[0], at[1]);
    return descent(hand, q, at, around, Math.max(high, 0.03), f - arc(hand, tip.r, tip.z));
  }
  /** The plan that is under way still holds while the hand, led to `q`, is on its line. */
  private onLine(plan: Descent, q: Angles): boolean {
    if (!this.hand) return false;
    const { tip, f } = chain(this.hand, this.due(q));
    const [dr, dz] = [tip.r - plan.low.r, tip.z - plan.low.z];
    const [lr, lz] = [plan.top.r - plan.low.r, plan.top.z - plan.low.z];
    const off = Math.abs(dr * lz - dz * lr) / Math.hypot(lr, lz);
    return off < 0.006 && Math.abs(f - plan.f) < 4 * DEG && Math.abs((q[this.hand.yaw] ?? 0) - plan.turn) < 2 * DEG;
  }
  /**
   * The edge of the floor that the hand can take from, in the axes of the body: a closed line. It is worked out once for
   * the way the robot stands, and kept while it walks.
   */
  zone(): Vec[] {
    const { hand } = this;
    const around = this.around();
    const q = this.controls.armNow();
    if (!hand || !around || !q) return this.outline?.line ?? [];
    const key = [around.body.height, around.body.roll, around.body.pitch, +this.gripped]
      .map((v) => v.toFixed(3))
      .join();
    if (this.outline && (this.outline.key === key || this.state?.status !== 'ready')) return this.outline.line;
    const [near, far]: [Vec[], Vec[]] = [[], []];
    for (let turn = -40; turn <= 40; turn += 5) {
      const free: number[] = [];
      const [c, s] = [Math.cos(turn * DEG), Math.sin(turn * DEG)];
      for (let r = 0.05; r <= 0.27; r += 0.01) {
        const at: Vec = [hand.x + r * c, hand.y + r * s, 0];
        if (typeof descent(hand, q, at, around, HOVER, 0, JAWS, this.gripped) !== 'string') free.push(r);
      }
      const [from, to] = [free[0], free.at(-1)];
      if (from === undefined || to === undefined) continue;
      near.push([hand.x + (from - 0.005) * c, hand.y + (from - 0.005) * s, 0]);
      far.push([hand.x + (to + 0.005) * c, hand.y + (to + 0.005) * s, 0]);
    }
    const line = [...far, ...near.reverse()].map(([x, y]): Vec => [x, y, this.floorZ(x, y)]);
    this.outline = { key, line };
    return line;
  }

  // ---------------------------------------------------------------- what is pressed

  /**
   * The arm goes to where the hand looks at the floor from above. The jaws stay as they are: something may be between them
   * of which the robot does not say that it holds it.
   */
  look() {
    if (this.goes) return;
    const no = this.controls.blocked('arm-drag') || (this.controls.seeing ? '' : 'Video paused');
    if (no) {
      this.controls.robot.note(no);
      return;
    }
    this.view = this.goes = true;
    this.looked = this.chosen = this.steady = false;
    this.aim = undefined;
    const { ended } = this;
    this.markAt(undefined);
    this.ended = this.looks ? ended : ''; // the button that is down may have just told how its hold ended
    this.begin();
    this.tick();
  }
  /** The floor is looked at no more. The arm stays where it is. */
  leave() {
    if (!this.view) return;
    this.cancel();
    this.view = false;
    this.markAt(undefined);
  }
  /** One press looks at the floor, the next one looks ahead again, or ends the way there. */
  toggle() {
    const went = this.goes;
    if (!this.view) this.look();
    else if (went || !this.info.poses['look_ahead']) this.leave();
    else this.controls.go('go-look_ahead', true); // which leaves it
  }
  /** The button is held, or the arm is on its way to look at the floor. */
  get busy() {
    return this.held || this.goes;
  }
  /** The button is down; false when nothing comes of it. */
  hold(from = ''): boolean {
    if (this.busy) return false;
    const no =
      this.controls.blocked('arm-drag') ||
      (this.controls.seeing ? '' : 'Video paused') ||
      (this.shown.does ? '' : this.shown.why);
    if (no) {
      this.controls.robot.note(no);
      return false;
    }
    this.from = from;
    if (this.shown.does === 'look') {
      this.looks = true;
      this.look();
      return true;
    }
    this.held = true;
    this.spent = false;
    this.ended = '';
    this.tick();
    return true;
  }
  /** The button is up: everything that it moved stops where it is, the jaws too. */
  release(from = this.from) {
    if (from !== this.from) return;
    if (this.looks && this.goes) this.cancel();
    this.looks = false;
    if (!this.held) return;
    this.held = false;
    this.stop();
    this.show();
  }
  /** Another finger, or the mouse, came down somewhere while the button is held: that ends it. */
  second(from: string) {
    if ((this.held || this.looks) && from !== this.from) this.cancel();
  }
  /**
   * Stop, another control or finger, or no control of the robot any more. What still holds the button does nothing until
   * it is pressed anew. `jaws`: they may still be told to stop.
   */
  cancel(why = '', jaws = true) {
    if (!this.busy) return;
    this.held = this.goes = this.looks = false;
    this.stop(jaws);
    if (why) this.controls.robot.note(why);
    this.show();
  }
  private stop(jaws = true) {
    if (this.walks) this.controls.quit(BY_TAKE);
    this.walks = '';
    this.letGo();
    if (jaws) this.controls.gripStays();
    if (this.step) this.rest = this.step;
    this.step = '';
  }
  /** what is held is as high as it goes before it goes over the mark */
  private up = false;
  private begin() {
    this.was = {};
    this.stalls = 0;
    this.first = true;
  }
  private first = true;
  /** How far the jaws are open, 0 to 1, as the robot reports them. */
  private jaws(): number {
    const joint = this.info.joints.find((j) => j.direct && j.opening);
    const at = joint && this.measured()?.[joint.name];
    const [closed, open] = joint?.opening ?? [0, 1];
    return at === undefined ? 0 : between((at - closed) / (open - closed), [0, 1]);
  }
  private jawsTo(part: number) {
    this.controls.gripTo(part);
  }

  // ---------------------------------------------------------------- what goes on

  /** Called whenever the robot has reported, or the page has a moment: the next piece of what the button does. */
  tick() {
    const { hand } = this;
    const q = this.controls.armNow();
    const is = this.measured();
    const fresh = this.state !== this.reported;
    this.reported = this.state;
    if (!hand || !q || !is) {
      this.show();
      return;
    }
    // whatever ended the robot's motion ended this, too
    if (this.busy && this.controls.blocked('arm-drag')) {
      this.cancel('', false);
      return;
    }
    if (this.view && this.state?.posture !== 'standing') this.leave();
    if (!this.held && !(this.goes && this.first)) this.byHand(hand, q);
    if (this.goes) this.toLook(hand, q, is, fresh);
    else if (this.held && !this.spent) this.onward(hand, q, is, fresh);
    this.show();
  }
  /**
   * Whoever moves the arm by hand has taken it: the way to the floor view ends, and a hand that points elsewhere takes the
   * mark with it. A wrist that is turned does not: the mark stays, and the jaws turn there.
   */
  private byHand(hand: Hand, q: Angles) {
    const [at, roll] = [this.pointsAt(q), q[hand.roll ?? ''] ?? 0];
    const was = this.pointed;
    if (!this.elsewhere()) {
      this.pointed = { at, roll };
      return;
    }
    if (this.goes) this.cancel();
    if (!at || !was.at || Math.hypot(at[0] - was.at[0], at[1] - was.at[1]) > 0.005) {
      this.looked = false;
      this.chosen = true;
      if (this.mark || this.plan) this.markAt(undefined);
    } else if (roll !== was.roll) {
      if (this.across !== undefined) this.across += roll - was.roll;
      if (this.rest === 'up') this.roll = roll;
      else this.plan = this.roll = undefined;
      this.pointed = { at: was.at, roll };
    }
  }
  /**
   * Arm and jaws come no nearer to where they are led. Counted in reports of the robot, and in full only in those that say that
   * it was told to go on, or to be where the arm is led: over a slow connection it stands still because it has not heard yet.
   * What counts is the way made, not that an angle changes: a servo that reports to and fro makes none.
   */
  private stalled(q: Angles, is: Angles, fresh: boolean): boolean {
    const told = this.controls.angles() ?? q;
    const rest = (a: Angles) => Object.keys(told).reduce((sum, n) => sum + Math.abs((a[n] ?? Infinity) - (q[n] ?? 0)), 0);
    // the arm only: jaws that hold something are told by the robot itself how far to press
    const off = (a: Angles, b: Angles) =>
      Math.max(...this.controls.joints.map((n) => Math.abs((a[n] ?? 0) - (b[n] ?? 0))));
    if (rest(is) < rest(this.was) - STILL) [this.was, this.stalls] = [is, 0];
    else if (fresh) this.stalls += off(told, q) < 1e-3 || off(told, this.told) > 1e-3 ? UNHEARD : 1;
    if (fresh) this.told = told;
    return this.stalls >= STALLED * UNHEARD;
  } // prettier-ignore
  private apart(hand: Hand, q: Angles, to: { r: number; z: number }, turn: number): number {
    const { tip } = chain(hand, q);
    return Math.hypot(tip.r - to.r, tip.z - to.z) + Math.abs((q[hand.yaw] ?? 0) - turn) * Math.abs(tip.r);
  }
  /** The hand goes over the place, and then tilts there until it points down the line: it may have been tilted before. */
  private above(hand: Hand, q: Angles, { turn, top, f }: Posture, roll: { roll?: number }): boolean {
    const turned = roll.roll === undefined || Math.abs((q[hand.roll ?? ''] ?? 0) - roll.roll) < DEG;
    if (turned && this.apart(hand, q, top, turn) < 0.001 && Math.abs(chain(hand, q).f - f) > DEG / 10)
      return this.lead({ what: 'tilt', to: f });
    return this.lead({ what: 'hand', turn, r: top.r, z: top.z, ...roll });
  }
  /** Where the hand looks at the floor from: its near edge at the foot of the picture and the floor ahead above it. */
  private aimed(hand: Hand, q: Angles, around: Around): Posture | string {
    const { shape } = this.controls;
    const near = this.zone()
      .filter((p) => p[0] > hand.x && Math.abs(p[1] - hand.y) < 0.02)
      .sort((a, b) => a[0] - b[0])[0];
    const from = shape && this.camera && near && looking(hand, shape, q, around, this.camera, near);
    return from || descent(hand, q, HOME, around, HOVER);
  }
  private toLook(hand: Hand, q: Angles, is: Angles, fresh: boolean) {
    const around = this.around();
    const plan = this.aim ?? (around ? this.aimed(hand, q, around) : 'Stand up first');
    if (typeof plan === 'string') { this.cancel(plan); return; }
    this.aim = plan;
    // empty jaws go back to lying square to the robot
    const roll = this.gripped ? undefined : plan.turn;
    const top = this.ordered(hand, q, plan, plan.top);
    const ok = this.above(hand, q, { ...plan, top, f: top.f }, roll === undefined ? {} : { roll });
    this.first = false;
    // led all the way, and with the direction of the hand: what the servos report comes one after the other
    const due = this.due(q);
    const led = this.apart(hand, due, plan.top, plan.turn) < 0.001 && Math.abs(chain(hand, due).f - plan.f) < DEG / 5;
    const far = this.apart(hand, is, plan.top, plan.turn) + Math.abs(chain(hand, is).f - plan.f) * 0.1;
    const turned = roll === undefined || Math.abs((q[hand.roll ?? ''] ?? roll) - roll) < DEG;
    const still = this.stalled(q, is, fresh);
    if (still && led && turned && !this.steady && this.weighs(hand, q, is)) {
      // now that it is known how far the arm sags the hand goes up by that much: else the picture shows less than it shall
      this.steady = true;
      this.begin();
      return;
    }
    if (!ok || (led && turned && far < THERE) || still) {
      // barred on the way, it is not there, and the button offers to go on
      this.looked = led;
      this.goes = false;
      this.letGo();
    }
  } // prettier-ignore
  private next(step: Step) {
    this.step = step;
    this.begin();
  }
  /**
   * Leads the arm, as one pointer that stays down from the first step to the last: between two steps nothing is let go of,
   * so the robot's motion never ends and begins anew in the same moment.
   */
  private lead(drag: Drag): boolean {
    let ok = this.controls.dragTo(drag, this.leads ? '' : BY_TAKE);
    if (!ok && this.leads) ok = this.controls.dragTo(drag, BY_TAKE);
    this.leads = ok;
    return ok;
  }
  private leads = false;
  private letGo() {
    this.leads = false;
    this.controls.lift(BY_TAKE);
  }
  /** `keeps`: the mark stays where it was put. */
  private end(with_: string, keeps = false) {
    this.ended = with_;
    this.spent = true;
    this.step = '';
    this.plan = this.roll = undefined;
    this.rest = '';
    if (this.walks) this.controls.quit(BY_TAKE); // at once: a short leg is no press that has a least time
    this.walks = '';
    this.letGo();
    if (!keeps) this.mark = this.across = undefined;
    // it is no longer where it looks at the floor; and what was put down came straight down, not along the line of the hand
    this.looked = false;
    this.chosen = !this.puts || this.gripped;
  }
  private onward(hand: Hand, q: Angles, is: Angles, fresh: boolean) {
    if (this.step === 'walk') { this.walk(); return; }
    const { rest } = this;
    if (!this.step && this.plan && this.onLine(this.plan, q) && (rest === 'up' || rest === 'close' || (rest === 'open' && this.puts))) this.next(rest);
    else if (!this.step) {
      // a hand that was stopped on its way down goes on from there
      const plan = this.plan && this.onLine(this.plan, q) ? this.plan : this.way();
      if (typeof plan === 'string') {
        if (this.mark && plan !== 'Stand up first' && plan !== 'No data') { this.walk(); return; }
        this.end(plan, true); return;
      }
      if (plan !== this.plan) {
        this.puts = this.gripped;
        this.roll = this.rollAt(q, plan.turn);
      }
      this.plan = plan;
      this.touched = this.up = this.again = this.caught = this.steady = false;
      this.next('over');
    }
    const { plan } = this;
    if (!plan) return;
    const roll = this.roll === undefined ? {} : { roll: this.roll };
    const still = this.stalled(q, is, fresh);
    const due = this.due(q);
    /** It was led all the way, and is there as nearly as servos that carry an arm get. */
    const there = (end: { r: number; z: number }) => {
      const far = this.apart(hand, is, end, plan.turn);
      return this.apart(hand, due, end, plan.turn) < 0.001 && (far < THERE || (still && far < NEARLY));
    };
    const to = (end: { r: number; z: number }) => this.lead({ what: 'line', turn: plan.turn, ...this.ordered(hand, q, plan, end), sags: this.sags, ...roll });
    // what was caught by its corners turns between the jaws, also on the way up, until it lies flat against them. Then it is
    // thinner, and they close on
    if ((this.step === 'close' || this.step === 'up') && !this.puts) {
      if (this.caught && !this.gripped) this.jawsTo(this.again ? 0 : ALMOST);
      this.caught = this.gripped;
    }
    if (this.step === 'over') {
      // over the mark first, unless the hand is on its line already. There it stands still, to see how far the arm sags
      const turned = this.roll === undefined || Math.abs((q[hand.roll ?? ''] ?? 0) - this.roll) < 2 * DEG;
      if (turned && (this.onLine(plan, q) || (Math.abs(chain(hand, due).f - plan.f) < DEG && this.apart(hand, due, plan.top, plan.turn) < 0.001))) {
        if (!this.steady) {
          if (!still) return;
          if (!this.weighs(hand, q, is)) { this.end(TOUCH, true); return; }
          this.steady = true;
          // the body has sunk, too, under an arm that is stretched out
          const now = this.mark && this.way();
          if (now && typeof now !== 'string') this.plan = now;
        }
        this.next(this.puts || this.jaws() > 0.9 ? 'down' : 'open');
        return;
      }
      const top = this.ordered(hand, q, plan, plan.top);
      // what is held goes up first and then over, so that it comes from above whatever stands there
      const { tip } = chain(hand, q);
      const low = this.puts && !this.up && tip.z < top.z - 0.02;
      if (!low) this.up = true;
      const ok = low
        ? this.lead({ what: 'hand', turn: q[hand.yaw] ?? 0, r: tip.r, z: top.z })
        : this.above(hand, q, { ...plan, top, f: top.f }, roll);
      this.first = false;
      if (low && still) {
        this.up = true;
        this.begin();
      } else if (!ok || still) this.end(this.controls.get().limit || OUT, true);
    } else if (this.step === 'open' && !this.puts) {
      // jaws that are not open yet open before they go down
      if (this.first) this.jawsTo(1);
      this.first = false;
      if (this.jaws() > 0.9 || still) this.next('down');
    } else if (this.step === 'down') {
      const ok = to(plan.low);
      this.first = false;
      if (there(plan.low)) this.next(this.puts ? 'open' : 'close');
      else if (!ok || still) {
        // something is in the way before the floor: what is held is let go of just above it, as over a cup, for a hand that
        // leans does not get far into one; nothing is taken from on top of a thing
        this.touched = true;
        if (this.puts) this.plan = { ...plan, low: { r: plan.low.r, z: chain(hand, is).tip.z + CLEAR } };
        this.next(this.puts ? 'open' : 'up');
      }
    } else if (this.step === 'close') {
      if (this.first) this.jawsTo(this.again ? 0 : ALMOST);
      this.first = false;
      if (this.jaws() < 0.03 && plan.deep) {
        // nothing there so high: the picture told too much, and it lies below
        this.plan = { ...plan, low: plan.deep, deep: undefined };
        this.next('open');
        return;
      }
      if (this.jaws() < 0.03 || this.stalls >= 3 * STALLED * UNHEARD) this.next('up');
    } else if (this.step === 'open') {
      if (this.first && this.touched && to(plan.low)) {
        const led = this.apart(hand, due, plan.low, plan.turn) < 0.001;
        if (!led || !(still || this.apart(hand, is, plan.low, plan.turn) < THERE)) return;
        this.begin();
      }
      if (this.first) this.jawsTo(1);
      this.first = false;
      if (this.jaws() > 0.9 || still) this.next('up');
    } else if (this.step === 'up') {
      const ok = to(plan.top);
      this.first = false;
      const far = this.apart(hand, is, plan.top, plan.turn);
      // a hand that was led against something is led back from in there first, and stands still so long
      if (far < THERE || !ok || (still && this.apart(hand, due, plan.top, plan.turn) < 0.001)) {
        const took = !this.puts && this.gripped;
        if (!this.puts) this.hangs = took ? plan.low.z - this.floorZ(hand.x + plan.low.r * Math.cos(plan.turn), hand.y + plan.low.r * Math.sin(plan.turn)) : 0;
        const stuck = !this.puts && !took && !this.touched && this.jaws() > 0.05;
        // what slips a little is held no more by the robot's word, and a new order closes the jaws on it again
        if (stuck && !this.again) { this.again = true; this.next('close'); return; }
        this.end(this.puts ? (this.gripped ? STUCK : this.touched ? EARLY : PUT) : took ? HELD : this.touched ? TOUCH : stuck ? UNSURE : NOTHING);
        // nothing was taken: the same hold goes on to where all of the floor is seen, to press on it again
        if (!this.puts && !took && !stuck) {
          this.held = this.chosen = false;
          this.looks = true;
          this.look();
        }
      }
    }
  } // prettier-ignore
  /** Steps until the mark lies where the hand can take from: first to the side, then ahead or back, one at a time. */
  private walk() {
    const at = this.at();
    if (!at) { this.end(OUT, true); return; }
    const [ahead, left] = [at[0] - HOME[0], at[1] - HOME[1]];
    if (Math.abs(left) < 0.012) this.walked.side = true;
    else if (Math.abs(left) > 0.03) this.walked.side = false;
    // where a low body bars the hand still, it goes on: else the button would offer the same steps again and again
    if (Math.abs(ahead) < (typeof this.way() === 'string' ? 0.005 : 0.02)) this.walked.ahead = true;
    else if (Math.abs(ahead) > 0.04) this.walked.ahead = false;
    const want = !this.walked.side ? (left > 0 ? 'walk-left' : 'walk-right') : !this.walked.ahead ? (ahead > 0 ? 'walk-forward' : 'walk-back') : '';
    if (want !== this.walks) {
      if (this.walks) this.controls.quit(BY_TAKE);
      this.walks = want && this.controls.press(want, BY_TAKE) ? want : '';
      if (want && !this.walks) { this.end(this.controls.blocked(want) || OUT, true); return; }
    }
    this.step = 'walk';
    // it has walked: the button comes up before the arm goes
    if (!want) this.end(CLOSER, true);
  } // prettier-ignore

  private show() {
    const way = this.held || this.goes ? undefined : this.way();
    const q = this.controls.armNow();
    const lifts = this.rest === 'up' && !!this.plan && !!q && this.onLine(this.plan, q);
    const does: Does = way === undefined ? this.shown.does : lifts ? 'lift' : typeof way !== 'string' ? (this.gripped ? 'put' : 'take') : way === 'Stand up first' || way === 'No data' ? '' : this.mark ? 'walk' : this.looked ? '' : 'look';
    const why = way === undefined ? this.shown.why : typeof way === 'string' ? way : '';
    const { step } = this;
    const next: Taking = { at: this.at(), set: !!this.mark, does: this.held && this.step === 'walk' ? 'walk' : this.held && this.step ? (this.puts ? 'put' : 'take') : does, why, step, ended: this.ended, goes: this.goes, view: this.view, held: this.held };
    if (JSON.stringify(next) === JSON.stringify(this.shown)) return;
    this.shown = next;
    this.controls.changed();
  } // prettier-ignore
}
