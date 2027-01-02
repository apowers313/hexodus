// What is pressed, and the one wish that follows from it. Walking, body and arm go in one message, twenty times a second,
// through the one motion that live.ts keeps going: control, Stop, silence and a slow connection are its matter.
// No drawing and no mouse here: press.ts says what is pressed.
import type { RobotInfo } from '../contract/http.ts';
import type { State } from '../contract/live.out.ts';
import type { Motion, Wish } from '../robot/live.ts';
import {
  type Angles, type Around, between, type Body, chain, DEG, type Hand, handLow, handOf, arc, lead, mix, pushed, sinks, slide, standing, toward, wayTo, worse,
} from '../robot/hand.ts'; // prettier-ignore
import { angle, measured, poseNow, poseTitle } from '../robot/moves.ts';
import type { Session } from '../robot/session.ts';
import { limited, LOOK, speedNow, type Way } from '../robot/way.ts';
import { deg, isDown, jointTitle, leaning, noWalking, other } from '../robot/words.ts';
import { ready, slow } from './app.ts';
import { BY_TAKE, Take } from './take.ts';

export type Speed = 'Slow' | 'Normal' | 'Fast';
type Axis =
  | 'x'
  | 'y'
  | 'turn'
  | 'height'
  | 'roll'
  | 'pitch'
  | 'out'
  | 'up'
  | 'base'
  | 'tilt'
  | 'wrist'
  | 'take'
  | `joint:${string}`;
interface Act {
  key: string;
  name: string;
  axis: Axis;
  way: 1 | -1;
  doing: string;
  /** it ends here and not at the end of its joint: radians */
  to?: number;
}
const A = (key: string, name: string, axis: Axis, way: 1 | -1, doing = 'Moving the arm'): Act => ({ key, name, axis, way, doing }); // prettier-ignore
const BODY = 'Moving the body';
/** Everything that moves while it is pressed. */
export const ACTS: Record<string, Act> = {
  'walk-turn-left': A('q', 'Turn left', 'turn', 1, 'Turning left'),
  'walk-forward': A('w', 'Walk forward', 'x', 1, 'Walking forward'),
  'walk-turn-right': A('e', 'Turn right', 'turn', -1, 'Turning right'),
  'walk-left': A('a', 'Step left', 'y', 1, 'Stepping left'),
  'walk-back': A('s', 'Walk backward', 'x', -1, 'Walking backward'),
  'walk-right': A('d', 'Step right', 'y', -1, 'Stepping right'),
  'body-up': A('r', 'Raise the body', 'height', 1, BODY),
  'body-down': A('f', 'Lower the body', 'height', -1, BODY),
  'body-forward': A('ArrowUp', 'Tilt the body forward', 'pitch', 1, BODY),
  'body-back': A('ArrowDown', 'Tilt the body back', 'pitch', -1, BODY),
  'body-left': A('ArrowLeft', 'Tilt the body left', 'roll', -1, BODY),
  'body-right': A('ArrowRight', 'Tilt the body right', 'roll', 1, BODY),
  'arm-out': A('i', 'Hand out', 'out', 1),
  'arm-in': A('k', 'Hand in', 'out', -1),
  'arm-left': A('j', 'Turn arm left', 'base', 1),
  'arm-right': A('l', 'Turn arm right', 'base', -1),
  'arm-up': A('y', 'Hand up', 'up', 1),
  'arm-down': A('h', 'Hand down', 'up', -1),
  'arm-tilt-up': A('t', 'Tilt the hand up', 'tilt', -1),
  'arm-tilt-down': A('g', 'Tilt the hand down', 'tilt', 1),
  'arm-roll-left': A('u', 'Turn the wrist left', 'wrist', 1),
  'arm-roll-right': A('o', 'Turn the wrist right', 'wrist', -1),
  'take-hold': A('b', 'Hold to grab', 'take', 1),
};
/** Everything that goes to its end by itself after one press; the same press again cancels it. */
export const GOES: Record<string, string> = {
  'grip-open': 'n',
  'grip-close': 'm',
  'body-level': 'x',
  'take-view': 'p',
};
export type StickName = 'walk' | 'turn' | 'reach' | 'lift';
const SIDES = ['up', 'down', 'left', 'right'] as const;
type Side = (typeof SIDES)[number];
export interface StickKind {
  name: string;
  small: boolean;
  /** one of its two things at a time: the way that the knob leaves the middle holds until it is back */
  split: boolean;
  /** the part of its way at which each of its two ways begins: what is done by mistake when a thumb drifts begins later */
  least: readonly [right: number, up: number];
  /** what a push to each side does: the same as the control of that name */
  acts: Record<Side, string>;
  /** the signs on its ring, where they are not those of the controls */
  signs?: Record<Side, string>;
  /** what its name says while it is pushed straight to one side */
  says?: Record<Side, string>;
  /** and what a note says where that goes no farther */
  ends?: Record<Side, string>;
}
/** The joint that opens and closes, if the robot has one. */
const gripOf = (info: RobotInfo) => info.joints.find((j) => j.direct && j.opening)?.name;
/** What each joystick does. Each way of the small pair turns one servo and no other. */
export function sticksOf(hand: Hand | undefined): Record<StickName, StickKind> {
  const { yaw, tilts: [shoulder, elbow, wrist], signs } = hand ?? { yaw: '', tilts: ['', '', ''], signs: [1, 1, 1] };
  const one = (joint: string, way: number) => `joint:${joint}:${way > 0 ? 1 : -1}`;
  return {
    walk: {
      name: 'Walk', small: false, split: false, least: [0, 0],
      acts: { up: 'walk-forward', down: 'walk-back', left: 'walk-left', right: 'walk-right' },
    },
    turn: {
      name: 'Turn, height', small: false, split: true, least: [0, 0.35],
      acts: { up: 'body-up', down: 'body-down', left: 'walk-turn-left', right: 'walk-turn-right' },
    },
    reach: {
      name: 'Camera', small: true, split: false, least: [0, 0],
      acts: { up: one(wrist, -signs[2]), down: one(wrist, signs[2]), left: one(yaw, 1), right: one(yaw, -1) },
      signs: { up: 'arm-tilt-up', down: 'arm-tilt-down', left: 'arm-left', right: 'arm-right' },
      says: { up: 'Camera up', down: 'Camera down', left: 'Camera left', right: 'Camera right' },
      ends: { up: 'The camera tilts no farther', down: 'The camera tilts no farther', left: 'The arm turns no farther', right: 'The arm turns no farther' },
    },
    lift: {
      name: 'Shoulder, elbow', small: true, split: true, least: [0, 0],
      acts: { up: one(shoulder, signs[0]), down: one(shoulder, -signs[0]), left: one(elbow, signs[1]), right: `${one(elbow, -signs[1])}:straight` },
      signs: { up: 'arm-up', down: 'arm-down', left: 'arm-in', right: 'arm-out' },
      says: { up: 'Shoulder forward', down: 'Shoulder back', left: 'Elbow: fold in', right: 'Elbow: stretch out' },
      ends: { up: 'The arm leans no farther', down: 'The arm leans no farther', left: 'The elbow folds no farther', right: 'The elbow is straight' },
    },
  };
} // prettier-ignore
export const goPose = (pose: string) => `go-${pose}`;
/** The keys 7 8 9 0 - and = take the stored positions in the order of the robot's description. */
export const digitOf = (info: RobotInfo, pose: string) => '7890-='[Object.keys(info.poses).indexOf(pose)] ?? '';
export const keysOf = (info: RobotInfo): Map<string, string> =>
  new Map([
    ...Object.entries(ACTS).map(([id, { key }]) => [key, id] as const),
    ...Object.entries(GOES).map(([id, key]) => [key, id] as const),
    ...Object.keys(info.poses).flatMap((p) => (digitOf(info, p) ? [[digitOf(info, p), goPose(p)] as const] : [])),
  ]);

export const SHARE: Record<Speed, number> = { Slow: 0.5, Normal: 0.75, Fast: 1 };
const HAND: Record<Speed, number> = { Slow: 0.04, Normal: 0.07, Fast: 0.12 }; // meters a second
/** A stored position in which the hand points down this steeply is there to take something: the gripper opens on the way. */
const DOWNWARD = 160 * DEG;
const TURN: Record<Speed, number> = { Slow: 15 * DEG, Normal: 30 * DEG, Fast: 60 * DEG };
const BODY_RATE = { height: 0.025, roll: 10 * DEG, pitch: 10 * DEG };
const POSE_RATE = 40 * DEG;
const GRIP_RATE = 0.8;
const NEAR = 0.025; // meters a second at which the hand arrives at the end of its way down; 0.1 m before it, it has its own speed
const HANDLE = 90 * DEG; // a second: the wrist that follows its ring
const LEAN = 45 * DEG; // and the hand that follows its arc: its wrist then goes about as fast as a hand that is led
const GENTLY = HAND.Slow / HAND.Fast; // what picking up does by itself is so much slower than a hand that a pointer leads
const LEADS = 0.02; // meters that the hand is led ahead of where the servos say it is, straight down and beside its sag: so far it presses at most
const ROOM = 350; // milliseconds that the arm's target may be ahead of the arm
const LEAST = (id: string) => (id.startsWith('walk') ? 600 : 200); // a press lasts at least this long
const SHORT = 250;
const STEP = 1000;
/** A second press on the same control this soon is a double click, not a change of mind. */
const TWICE = 600;
/** What is pressed this soon after a stop was meant for the time before it. */
const MEANT_BEFORE = 500;
const PARTS = ['height', 'roll', 'pitch'] as const;
/** What a pointer draws on the lidar picture to steer with: ahead, left and turning, and where each is full speed. */
export type Curve = [number, number, number];
const FULL: Curve = [1, 0.6, 1.3];

const CLOSE = 'Hand near the floor: walking slowly';
const LEVELS = 'Walking levels the body a little. Raise the hand first.';
const PAUSED = 'Video paused: one step at a time';
const REST = 'The arm waits until the feet are down';
const FIRST = 'Let the robot stand still first';

/** The way that a click on a walking button leads: these steps, which are always slow. */
export const wayOf = (info: RobotInfo, id: string, steps: number): Way => {
  const top = info.max_speed ?? [0, 0, 0];
  const asked = (['x', 'y', 'turn'] as const).map((a, k) => ACTS[id]?.axis === a ? ACTS[id].way * SHARE.Slow * (top[k] ?? 0) : 0); // prettier-ignore
  return [...limited(asked, top), (steps > 1 ? steps * STEP : LEAST(id)) / 1000];
};
/** The name of what holds a control: a finger by its number, or the mouse by its own. A key is `key` and its place. */
export const pointerOf = ({ pointerId }: { pointerId: number }) => `pointer ${pointerId}`;
export const isWalk = (id: string) => id.startsWith('walk');
/** All controls of one axis together, no more than one of them alone. */
const strength = (axis: Map<Axis, number>, a: Axis) => between(axis.get(a) ?? 0, [-1, 1]);
const isBody = (id: string) => id.startsWith('body');
type Line = 'arm' | 'grip' | 'level';
interface Held {
  since: number;
  up: number;
  from: string;
  steps: number;
  /** pressed while the video was paused: one step and no more */
  blind: boolean;
}
/** A finger on a joystick, and the controls that it pushes: each by 0 to 1. */
interface Thumb {
  from: string;
  pushes: Map<string, Push>;
}
interface Push {
  by: number;
  since: number;
  /** begun while the video was paused: one step and no more */
  blind: boolean;
  /** it does nothing any more until the knob was back in the middle */
  over: boolean;
}
interface Going {
  id: string;
  since: number;
  /** what is left of the way, for the arm */
  way: Angles[];
  /** a good deal slower than a stored position that was pressed */
  slowly?: boolean;
  /** how far the robot was from the end when it last came nearer, and when that was by its own clock: see `stuck` */
  rest: number;
  nearer: number;
  /** the jaws go to this angle and stop there */
  to?: number;
  /** and are asked for it at once */
  stays?: boolean;
  /** it closes the jaws, or was told to stop while it did: something may be between them */
  closes?: boolean;
}
const SET_OUT = { rest: Infinity, nearer: 0 };
/**
 * `turn`: the way the arm shall point, seen from above; without it the arm keeps its own. `wrist`: the wrist turned to
 * this angle. `tilt`: the hand pointing this way, about the point between its jaws. `line`: the point between the jaws
 * straight to r, z with the hand pointing along f all the way, as down to the floor and back. `roll`: the wrist turned
 * so at the same time. `sags`: so far ahead of itself each joint is led all the time, because it gives way under the arm. Radians.
 */
export type Drag =
  | { what: 'hand'; r: number; z: number; turn?: number; roll?: number }
  | { what: 'line'; r: number; z: number; turn: number; f: number; roll?: number; sags: Angles }
  | { what: 'body'; to: Partial<Body> }
  | { what: 'wrist' | 'tilt'; to: number };

/** What the page shows of it. */
export interface Shown {
  /** the controls that are on */
  on: readonly string[];
  limit: string;
  run: { step: number; steps: number } | null;
  /** the stored position the arm goes to */
  pose: string;
  dragging: Drag['what'] | '';
  /** what holds now: with Shift it is Fast */
  speed: Speed;
  /** a higher one waits for the next push */
  chosen: Speed;
  steps: number;
  /** the joysticks that a finger is on */
  thumbs: readonly StickName[];
  /** and how fast what each asks for goes, 0 to 1 of the robot's full speed */
  paces: Partial<Record<StickName, number>>;
  /** this window has the keyboard */
  focus: boolean;
}
type Choice = Pick<Shown, 'speed' | 'steps' | 'focus'>;

export class Controls {
  private chosen: Choice = { speed: 'Slow', steps: 1, focus: true };
  shown: Shown = {
    on: [],
    limit: '',
    run: null,
    pose: '',
    dragging: '',
    thumbs: [],
    paces: {},
    chosen: 'Slow',
    ...this.chosen,
  };
  readonly hand: Hand | undefined;
  /** fresh pictures; a screen without a camera or a lidar says true */
  seeing = true;
  scanning = true;
  /** where body and arm are led to at this moment, for the drawing */
  body: Body | undefined;
  arm: Angles | undefined;

  readonly robot: Session['live'];
  private readonly info: RobotInfo;
  readonly shape: Session['shape'];
  private readonly now: () => number;
  private readonly watchers = new Set<() => void>();
  readonly joints: string[];
  private readonly grip: string | undefined;
  /** what each joystick does */
  readonly sticks: ReturnType<typeof sticksOf>;
  /** the mark on the floor, and the button that is held to take what lies there */
  readonly take: Take;
  private viewAt = -Infinity;
  private motion: Motion | null = null;
  private held = new Map<string, Held>();
  private readonly thumbs = new Map<StickName, Thumb>();
  /** the speed in use, and whether it walks: a higher one is taken up between two walks */
  private used: Speed = 'Slow';
  private walks = false;
  private walksSince = 0;
  /** the part of the full speed that it walks with, where a joystick is at its ring */
  private walkShare = 0;
  /** joints that body, legs or floor are in the way of just now */
  private readonly barred = new Set<string>();
  private readonly going = new Map<Line, Going>();
  private run: { id: string; steps: number; since: number; step: number } | null = null;
  private drag: Drag | null = null;
  private steering: Curve | null = null;
  /** the pointer that drags, and the one that steers */
  private dragFrom = '';
  private steerFrom = '';
  private readonly holders = new Set<(from?: string) => void>();
  /** this page could move the robot when it last heard of it */
  private could = false;
  private shift = false;
  /** how far somebody has tilted the hand from where its arc has it, and how the arm was left then */
  private trim = 0;
  /** the height that a hand keeps which is pushed level */
  private level: number | undefined;
  /** where the point between the jaws stays while the hand is tilted by its arc */
  private pivot: { r: number; z: number } | undefined;
  private left: Angles = {};
  private tickAt = 0;
  private armAt = -Infinity;
  private armFrom = 0;
  private rate = 0;
  private movedAt = -Infinity;
  private limited = '';
  private limitAt = 0;
  /** the last two states show the arm at the same place */
  private still = false;
  private seen: { state: State; q: Angles | undefined } | undefined;
  private around: Around | undefined;
  /** the gripper was closing when the robot was stopped */
  private pinch = false;
  private opens: '' | 'asked' | 'cleared' = '';
  /** a new stop, or leaving the window, ends the wait for the gripper */
  private asks = 0;
  private stoppedAt = -Infinity;
  private seenStatus: State['status'] | undefined;
  /** what was canceled last: the second click of a double one must not begin it anew */
  private canceled = { id: '', at: -Infinity };

  constructor({ live, info, shape }: Pick<Session, 'live' | 'info' | 'shape'>, now = () => performance.now()) {
    this.robot = live;
    this.info = info;
    this.shape = shape;
    this.now = now;
    this.hand = handOf(info, shape);
    this.joints = info.joints.filter((j) => j.direct && !j.opening).map((j) => j.name);
    this.grip = gripOf(info);
    this.sticks = sticksOf(this.hand);
    this.take = new Take(this, info);
  }
  /** Follows the robot until the page is left. */
  start() {
    const end = this.robot.subscribe(() => {
      this.follow();
    });
    return () => {
      end();
      this.letGoAll();
    };
  }
  readonly subscribe = (watcher: () => void) => {
    this.watchers.add(watcher);
    return () => void this.watchers.delete(watcher);
  };
  readonly get = () => this.shown;
  /** Something that the page shows has changed. */
  changed() {
    for (const watcher of this.watchers) watcher();
  }

  // ---------------------------------------------------------------- what the robot says

  private get state() {
    return this.robot.view.state;
  }
  /** Angles of the arm, as they were sent to the servos last. */
  angles(): Angles | undefined {
    const all = Object.fromEntries(
      [...this.joints, ...(this.grip ? [this.grip] : [])].map((n) => [n, angle(this.info, this.state, n)]),
    );
    return Object.values(all).every((v) => v !== undefined) ? (all as Angles) : undefined;
  }
  /** Height and tilt of the body: as led there, else from the legs. While it walks the last ones at rest count. */
  bodyNow = () => this.body ?? this.around?.body;
  /** Height and tilt as the robot has them. */
  standsNow = () => this.around?.body;
  /** Body and feet as the arm has to keep clear of them; undefined while the robot does not stand. */
  aroundNow = () => this.around;
  /** The same by what the servos of the legs report, which give way under the body by about a centimeter. */
  sunkNow = () => {
    const { state } = this.robot.view;
    const legs = state && { ...this.legs(state), ...measured(this.info, state) };
    return (this.around && this.shape && legs && standing(this.shape, this.info, legs, 0.01)) || this.around;
  };
  /** Where the arm is led to, or is. */
  armNow = () => this.arm ?? this.angles();

  private follow() {
    const { view } = this.robot;
    const { state } = view;
    const can = (['walk', 'pose', 'joints'] as const).some((action) => ready({ view, state }, action));
    const cannot = this.could && !can;
    this.could = can;
    const ended = this.motion !== null && view.motion !== this.motion;
    // Stop, no control, no connection, lying, refused or too slow: whatever was held is forgotten, and what is still down
    // when the robot can move again does nothing until it is pressed anew
    if (ended || cannot) {
      this.pinch ||= this.going.get('grip')?.closes === true;
      if (ended) this.motion = null;
      this.letGoAll();
      if (ended && slow(view)) this.robot.note(slow(view));
    }
    if (state && state !== this.seen?.state) {
      const q = this.angles();
      const before = this.seen?.q;
      this.still = !!q && !!before && this.joints.every((n) => Math.abs((q[n] ?? 0) - (before[n] ?? 0)) < 1e-4);
      this.seen = { state, q };
      if (this.shape && state.posture === 'standing')
        this.around = standing(this.shape, this.info, this.legs(state)) ?? this.around; // prettier-ignore
      else this.around = undefined;
      if (this.robotMoves(state)) this.movedAt = this.now();
      if (state.status === 'stopped' && this.seenStatus !== 'stopped') this.stoppedAt = this.now();
      this.seenStatus = state.status;
      if (!view.stop && state.status !== 'stopped' && state.status !== 'settling') this.pinch = false;
      this.atRest(state);
    }
    if (view.stop) this.noOpening();
    if (this.opens === 'cleared' && state?.status !== 'stopped') {
      this.opens = '';
      this.go('grip-open');
    }
    if (this.arm && this.now() - this.armAt > 400) this.arm = undefined;
    this.show();
  }
  private legs = (state: State): Angles =>
    Object.fromEntries(this.info.joints.map((j, i) => [j.name, state.commanded[i] ?? state.measured[i] ?? NaN]));
  /** At rest the robot's own numbers count again. */
  private atRest(state: State) {
    if (this.motion || !this.body || !this.around || state.status !== 'ready' || this.robot.resting) return;
    const { body } = this.around;
    const off = (k: (typeof PARTS)[number]) => Math.abs((this.body?.[k] ?? 0) - body[k]);
    if (off('height') > 0.004 || off('roll') + off('pitch') > 1.5 * DEG) this.robot.note('Legs at full reach');
    this.body = undefined;
  }

  /**
   * Something moves, or did within the last second: by the robot's own report, whoever moves it, or because a control of
   * this page is on: held, on its way by itself, or about to be, as the gripper is while its stop is cleared. While somebody else is in control it may move at any moment, so a pause counts as moving. Esc and
   * Space both ask this and nothing else.
   */
  moving(): boolean {
    const { view } = this.robot;
    if (view.link !== 'on' || !view.state || this.motion || view.stop) return true; // not known is not at rest
    if (this.opens || this.thumbs.size || this.take.busy) return true;
    if (view.state.status === 'stopped') return false;
    return this.robotMoves(view.state) || other(view) !== null || this.now() - this.movedAt < 1000;
  }
  private robotMoves = (state: State | undefined) =>
    state !== undefined && (['moving', 'settling', 'lying_down'].includes(state.status) || state.playing !== undefined);

  /** Why nothing can move now; empty when it can. */
  blocked(id: string): string {
    const { view } = this.robot;
    const { state } = view;
    if (view.link !== 'on' || !state) return 'No connection';
    if (view.stop || state.status === 'stopped' || view.stopping) return 'The robot is stopped. Clear the stop first.';
    const by = other(view);
    if (!view.inControl) return by ? `${by.name} is in control` : 'This browser is not in control';
    if (slow(view)) return slow(view);
    if (id === 'grip-open' && isDown(state) && state.cannot.gripper === undefined) return '';
    if (!ready({ view, state }, isWalk(id) ? 'walk' : isBody(id) ? 'pose' : 'joints'))
      return isDown(state)
        ? 'Stand up first'
        : (isWalk(id) && noWalking(state, this.info)) || 'The robot is busy. Try again in a moment.';
    // before the page knows where feet and floor are it cannot keep the hand off them
    if (!this.around && (isBody(id) || (this.hand && !id.startsWith('grip') && !this.isGrip(id))) && !isWalk(id))
      return FIRST;
    return '';
  }
  /** What a control turns: its joint, if it is one joint, and which way. */
  private jointOf(id: string): [string, 1 | -1] | undefined {
    const { axis = '', way = 1 } = this.act(id) ?? {};
    const name = axis === 'base' ? this.hand?.yaw : axis === 'wrist' ? this.hand?.roll : axis.startsWith('joint:') ? axis.slice(6) : undefined; // prettier-ignore
    return name === undefined ? undefined : [name, way];
  }
  act(id: string): Act | undefined {
    const [, name = '', way, straight] = /^joint:(.*?):(-?1)(:straight)?$/.exec(id) ?? [];
    const joint = this.info.joints.find((j) => j.name === name);
    if (!joint) return ACTS[id];
    const to = Number(way) > 0 ? 1 : -1;
    const act = A(
      '',
      `${joint.title}, ${joint.words?.[to > 0 ? 1 : 0] ?? (to > 0 ? 'more' : 'less')}`,
      `joint:${name}`,
      to,
    );
    return straight ? { ...act, to: 0 } : act;
  }
  /** Why this one control does nothing now although the robot is ready: it is at its end. */
  atEnd(id: string): string {
    const act = this.act(id);
    if (!act) return '';
    const { axis, way } = act;
    if (axis === 'height' || axis === 'roll' || axis === 'pitch') {
      const limits = this.info.pose_limits[axis];
      const at = this.bodyNow()?.[axis];
      if (!limits || at === undefined) return 'No data';
      // where the robot itself says it is, a servo's smallest step off the end is the end
      const slack = this.body ? 1e-4 : axis === 'height' ? 0.002 : 0.5 * DEG;
      if (way > 0 ? at < limits[1] - slack : at > limits[0] + slack) return '';
      if (axis === 'height') return `The body is at its ${way > 0 ? 'highest' : 'lowest'}`;
      const end = limits[way > 0 ? 1 : 0];
      return `The body tilts ${leaning({ roll: 0, pitch: 0, [axis]: end })} deg at most`;
    }
    const [name, to] = this.jointOf(id) ?? [];
    if (name === undefined || to === undefined) return '';
    const joint = this.info.joints.find((j) => j.name === name);
    const at = this.armNow()?.[name];
    if (!joint || at === undefined) return 'No data';
    if (joint.opening) return this.gripAtEnd(to, at);
    if (to > 0 ? at < (act.to ?? joint.limits[1]) - 0.005 : at > (act.to ?? joint.limits[0]) + 0.005) return '';
    return `${joint.title} is at its limit, ${deg(at)} deg`;
  }
  private gripAtEnd(way: 1 | -1, at: number): string {
    const [closed, open] = this.info.joints.find((j) => j.name === this.grip)?.opening ?? [0, 0];
    if (way < 0 && this.state?.gripped) return 'The gripper is holding something';
    const [end, from] = way > 0 ? [open, closed] : [closed, open];
    return (end - at) * Math.sign(end - from) < 0.01 ? `The gripper is ${way > 0 ? 'open' : 'closed'}` : '';
  }
  /** Why a button is dimmed. */
  why(id: string): string {
    if (id.startsWith('grip'))
      return this.gripAtEnd(id === 'grip-open' ? 1 : -1, this.armNow()?.[this.grip ?? ''] ?? NaN);
    if (id === 'body-level') return this.leans() ? '' : 'The body is level';
    return this.atEnd(id);
  }
  leans = () => {
    const body = this.bodyNow();
    return !!body && Math.abs(body.roll) + Math.abs(body.pitch) > 0.3 * DEG;
  };

  // ---------------------------------------------------------------- what is pressed

  setShift(shift: boolean) {
    this.shift = shift;
    this.show();
  }
  choose(change: Partial<Choice>) {
    if (change.steps && this.wasCanceled(this.canceled.id)) return; // it stands where Cancel stood
    this.chosen = { ...this.chosen, ...change };
    this.show();
  }
  /** A walking or body control that is no button is held: a joystick of the large pair, or the way drawn on the map. */
  drives = () => this.steering !== null || this.thumbs.has('walk') || this.thumbs.has('turn');
  /** While nothing else walks, the speed chosen meanwhile counts from this push on, also right after the last one. */
  private newPush() {
    const held = [...this.held].some(([id, h]) => isWalk(id) && !h.up);
    if (!held && !this.run && !this.drives()) this.walks = false;
  }
  /** A finger comes down on a joystick. Nothing moves yet. */
  hold(stick: StickName, from: string): boolean {
    if (this.thumbs.has(stick)) return false;
    this.take.cancel();
    const no = Object.values(this.sticks[stick].acts).map((id) => this.blocked(id));
    if (no.every(Boolean)) {
      this.robot.note(no[0] ?? '');
      return false;
    }
    if (stick === 'walk' || stick === 'turn') this.newPush();
    this.thumbs.set(stick, { from, pushes: new Map() });
    this.show();
    return true;
  }
  /** How far it is pushed to the right and up, each -1 to 1. Only the finger that came down on it counts. */
  push(stick: StickName, from: string, right: number, up: number) {
    const thumb = this.thumbs.get(stick);
    if (thumb?.from !== from) return;
    const { pushes } = thumb;
    const want = new Map([
      [this.sticks[stick].acts[right > 0 ? 'right' : 'left'], Math.abs(right)],
      [this.sticks[stick].acts[up > 0 ? 'up' : 'down'], Math.abs(up)],
    ]);
    for (const id of pushes.keys()) if (!want.get(id)) pushes.delete(id);
    for (const [id, by] of want) {
      if (!by) continue;
      const push = pushes.get(id);
      if (push) {
        push.by = by;
        continue;
      }
      const no = this.blocked(id);
      if (no || this.atEnd(id)) this.robot.note(no || this.endOf(id));
      else {
        this.takes(id);
        this.cancelRun();
      }
      pushes.set(id, { by, since: this.now(), blind: !this.seeing, over: no !== '' });
    }
    if (this.pushed().length && !this.motion) this.begin();
    else this.show();
  }
  /** The same as `atEnd`, for who looks at the arm and not at its parts. */
  private endOf(id: string): string {
    for (const { acts, ends } of Object.values(this.sticks))
      for (const side of SIDES) if (ends && acts[side] === id && this.atEnd(id)) return ends[side];
    return this.atEnd(id);
  }
  /** How fast what this joystick asks for goes, 0 to 1 of the robot's full speed: what holds it back is taken off. */
  private paceOf(stick: StickName): number {
    const pushes = [...(this.thumbs.get(stick)?.pushes ?? [])].filter(([, push]) => !push.over);
    const goes = pushes.map(([id, { by }]) =>
      isWalk(id) ? by * this.walkShare : this.atEnd(id) || this.barred.has(this.jointOf(id)?.[0] ?? '') ? 0 : by,
    );
    return Math.round(100 * Math.hypot(...goes)) / 100;
  }
  /** What the joysticks push now, the strongest first. */
  private pushed = (): [id: string, push: Push][] =>
    [...this.thumbs.values()]
      .flatMap(({ pushes }) => [...pushes])
      .filter(([, push]) => !push.over)
      .sort(([, a], [, b]) => b.by - a.by);
  /** What was begun with a fresh picture, or a fresh scan, does not go on without it. */
  see(seeing: boolean, scanning: boolean) {
    this.seeing = seeing;
    if (!seeing) this.take.cancel('Video paused');
    this.scanning = scanning;
  }
  setFocus(focus: boolean) {
    this.choose({ focus });
  }
  /** Why a key does nothing on this screen. */
  whyNotHere(id: string, screen: string): string {
    const why = screen === '/' && this.blocked(id);
    if (why) return why;
    if (id === 'take-hold' && screen === '/') return 'Press P first, to look at the floor';
    return isWalk(id) ? 'Walking is on Home' : isBody(id) ? 'Moving the body is on Home' : 'The arm is on Home';
  }
  private isGrip = (id: string) => this.grip !== undefined && this.jointOf(id)?.[0] === this.grip;
  /** It turns the arm or leads the hand. The gripper is apart from that, as with its keys: each goes on beside the other. */
  private isArm = (id: string) => id.startsWith('arm') || (id.startsWith('joint') && !this.isGrip(id));
  /** Pushed with a joystick it goes on only with a fresh picture: whoever walks, or leads arm and camera, looks at that. */
  private needsSight = (id: string) => isWalk(id) || this.isArm(id);
  /** What is held takes its part from what goes there by itself. */
  private takes(id: string) {
    if (this.isArm(id)) this.going.delete('arm');
    if (this.isGrip(id)) this.going.delete('grip');
    if (isBody(id)) this.going.delete('level');
  }
  press(id: string, from: string, steps = 1): boolean {
    if (id === 'take-hold') return this.take.hold(from);
    if (from !== BY_TAKE) this.take.cancel(); // whatever else is pressed ends it
    const now = this.now();
    const no = this.blocked(id) || this.atEnd(id);
    if (no) {
      this.robot.note(no);
      return false;
    }
    if (this.wasCanceled(id) || this.endsRun(id)) return false;
    this.takes(id);
    if (isWalk(id)) this.newPush();
    this.held.set(id, { since: now, up: 0, from, steps, blind: !this.seeing });
    return this.begin();
  }
  /**
   * A short press still lasts its least time, so that it is a small step that can be seen. `clicked`: the pointer was let go
   * on the button; only then a short press begins a run of steps.
   */
  letGo(id: string, from: string, clicked = true) {
    if (id === 'take-hold') {
      this.take.release(from);
      return;
    }
    const held = this.held.get(id);
    if (!held || held.up || held.from !== from) return;
    const now = this.now();
    if (now - held.since < SHORT && held.steps > 1 && clicked && isWalk(id)) {
      this.held.delete(id);
      this.run = { id, steps: held.steps, since: now, step: 1 };
    } else held.up = now;
    this.show();
  }
  /** `end` runs when everything is let go of, or, with its name, when one pointer is. Whatever can be held asks for it. */
  onLetGo(end: (from?: string) => void) {
    this.holders.add(end);
    return () => void this.holders.delete(end);
  }
  /** What this one holds ends now, without the rest of its least time. */
  quit(from: string) {
    for (const [id, held] of this.held) if (held.from === from) this.held.delete(id);
    this.show();
  }
  /** One pointer is up, or gone: what it drags or presses ends. The others go on. */
  lift(from: string) {
    for (const end of this.holders) end(from);
    this.take.release(from);
    if (this.dragFrom === from) this.drag = null;
    if (this.steerFrom === from) this.steering = null;
    for (const [stick, thumb] of this.thumbs) if (thumb.from === from) this.thumbs.delete(stick);
    this.show();
  }
  /** The one way in which everything ends that is no release: after it no release may ever arrive. */
  letGoAll(why?: string) {
    const some = this.motion !== null;
    this.take.cancel('', false);
    this.motion = null;
    this.shift = false;
    this.forget();
    for (const end of this.holders) end();
    if (this.robot.view.motion) this.robot.letGo();
    if (some && why) this.robot.note(why);
    this.show();
  }
  private noOpening() {
    this.opens = '';
    this.asks++;
  }
  private forget() {
    this.held.clear();
    this.thumbs.clear();
    this.walks = false;
    this.going.clear();
    this.run = null;
    this.drag = null;
    this.steering = null;
    this.noOpening();
    this.limit('');
  }
  private wasCanceled = (id: string) => this.canceled.id === id && this.now() - this.canceled.at < TWICE;
  /** Any other control ends a run of steps and does its own; the same one again only ends it, or is a double click. */
  private endsRun(id: string): boolean {
    if (!this.run) return false;
    const same = this.run.id === id;
    if (!same || this.now() - this.run.since >= TWICE) this.cancelRun();
    if (!same) this.canceled = { id: '', at: -Infinity }; // no click of a double one: the next on the same button counts
    return same;
  }
  cancelRun() {
    if (!this.run) return;
    this.canceled = { id: this.run.id, at: this.now() };
    this.run = null;
    this.robot.note('Steps canceled');
    this.show();
  }
  /** Stopped while the jaws hold something, or while they were closing: Open then clears the stop first. */
  freesHand = () => {
    const { view } = this.robot;
    return (
      view.state?.status === 'stopped' && !view.stop && this.grip !== undefined && (view.state.gripped || this.pinch)
    );
  };
  /** Clears the stop, then opens the gripper and moves nothing else. */
  private async clearAndOpen() {
    if (this.opens) return;
    this.opens = 'asked';
    const ask = ++this.asks;
    const { state, clearFailed } = this.robot.view;
    const result = await this.robot.clearStop(state?.last_stop?.reason === 'tilted' || clearFailed?.part !== undefined);
    if (ask !== this.asks) return;
    this.opens = result?.ok && this.robot.view.inControl ? 'cleared' : '';
    this.follow();
  }

  /** The view for picking up was opened or closed just now, and the signs of the row stand elsewhere. */
  viewTurned = () => this.now() - this.viewAt < TWICE;
  /** What goes by itself: a stored position, the gripper, Level. `slowly`: as picking up goes, not as a stored position. */
  go(id: string, slowly = false) {
    if (id === 'take-view') {
      if (this.viewTurned()) return; // the second click of a double one
      this.viewAt = this.now();
      this.take.toggle();
      return;
    }
    if (id.startsWith('go-')) this.take.leave();
    else this.take.cancel();
    const line: Line = id.startsWith('go-') ? 'arm' : id.startsWith('grip') ? 'grip' : 'level';
    const now = this.now();
    const on = this.going.get(line);
    if (on?.id === id) {
      if (now - on.since < TWICE) return;
      this.going.delete(line);
      if (line === 'arm' && this.going.get('grip')?.since === on.since) this.going.delete('grip'); // it began with it
      this.canceled = { id, at: now };
      this.robot.note('Canceled');
      this.show();
      return;
    }
    if (this.wasCanceled(id)) return;
    if (id === 'grip-open' && this.freesHand() && now - this.stoppedAt > MEANT_BEFORE) {
      void this.clearAndOpen();
      return;
    }
    const from = this.arm ?? this.angles();
    const pose = this.info.poses[id.slice(3)];
    const opens = line === 'arm' && !!pose && !!from && this.opensFor({ ...from, ...pose });
    // as `along` ends it: an arm that was paused just before the position goes the rest of the way
    const near = poseNow(this.info, this.state) === id.slice(3) && !this.going.get('arm');
    const here =
      line === 'arm' && near && this.joints.every((n) => Math.abs((pose?.[n] ?? 0) - (from?.[n] ?? 0)) < DEG / 2);
    const no = this.blocked(id) || (!from ? 'No data' : line === 'arm' ? here && `Arm already at ${poseTitle(this.info, id.slice(3))}` : this.why(id)); // prettier-ignore
    if (no || !from) {
      if (here && opens && !this.blocked(id)) this.go('grip-open');
      else this.robot.note(no || 'No data');
      return;
    }
    this.endsRun(id);
    if (line === 'arm' && pose) {
      const found = wayTo(this.hand, from, pose, this.around);
      if (!found.way) {
        this.robot.note(found.why ?? '');
        return;
      }
      for (const h of [...this.held.keys()]) if (this.isArm(h)) this.held.delete(h);
      for (const [h, push] of this.pushed()) if (this.isArm(h)) push.over = true;
      if (this.drag?.what !== 'body') this.drag = null;
      this.going.set('arm', { id, since: now, way: found.way, slowly, ...SET_OUT });
      if (opens) this.going.set('grip', { id: 'grip-open', since: now, way: [], ...SET_OUT });
    } else this.going.set(line, { id, since: now, way: [], ...SET_OUT, closes: id === 'grip-close' });
    this.begin();
  }

  /** The jaws go to this part of their way, 0 closed and 1 open, and stop there. Called again, they follow. */
  gripTo(part: number): boolean {
    const [closed, open] = this.info.joints.find((j) => j.name === this.grip)?.opening ?? [0, 0];
    if (!this.grip) return false;
    const to = mix(closed, open, between(part, [0, 1]));
    const now = this.now();
    const on = this.going.get('grip');
    const i = this.info.joints.findIndex((j) => j.name === this.grip);
    const is = this.state?.measured[i] ?? this.armNow()?.[this.grip] ?? to;
    const way = (to - is) * Math.sign(closed - open); // more than nothing: closer together than they are
    const closes = way > 0.01 || (on?.closes === true && way > -0.01);
    if (on?.to !== undefined) {
      [on.to, on.since, on.closes] = [to, now, closes];
      return true;
    }
    const no = this.blocked('grip-close');
    if (no) {
      this.robot.note(no);
      return false;
    }
    this.going.set('grip', { id: 'grip-to', since: now, way: [], ...SET_OUT, to, closes });
    return this.begin();
  }

  /**
   * The jaws stop. What they were asked for last may be far beyond where they are: closing ones are asked for where the robot
   * has them by its last report, which keeps its squeeze on what they hold; opening ones go on to there, and never back.
   */
  gripStays() {
    const on = this.going.get('grip');
    this.going.delete('grip');
    const [closed, open] = this.info.joints.find((j) => j.name === this.grip)?.opening ?? [0, 0];
    const [asked, to] = [this.arm?.[this.grip ?? ''], this.angles()?.[this.grip ?? '']];
    if (this.motion && asked !== undefined && to !== undefined && (to - asked) * (open - closed) > 0)
      this.going.set('grip', { id: 'grip-to', since: this.now(), way: [], ...SET_OUT, to, stays: true, closes: on?.closes ?? false });
    this.show();
  } // prettier-ignore
  /** The hand points at the floor there, and the gripper is free and not open yet, and nobody moves it. */
  private opensFor(q: Angles): boolean {
    if (!this.hand || !this.grip || this.state?.gripped || this.why('grip-open')) return false;
    if ([...this.held.keys(), ...this.pushed().map(([id]) => id)].some((id) => this.isGrip(id))) return false;
    return this.pointsDown(q);
  }
  /** With the arm like this the hand points at the floor: what lies there is to be seen, and taken. */
  pointsDown = (q: Angles) => this.hand !== undefined && chain(this.hand, q).f >= DOWNWARD;

  /** Dragging a part in a drawing: it follows its pointer until that is let go. `from`: the pointer that begins it. */
  dragTo(drag: Drag, from = ''): boolean {
    if (from && from !== BY_TAKE) this.take.cancel();
    if (from && this.drag && from !== this.dragFrom) return false; // another finger has it
    if (!this.drag) {
      if (!from) return false; // it has ended although the pointer is still down
      const no = this.blocked(drag.what === 'body' ? 'body-drag' : 'arm-drag');
      if (no) {
        this.robot.note(no);
        return false;
      }
      if (drag.what === 'body') this.going.delete('level');
      else this.going.delete('arm');
      this.dragFrom = from;
      this.pivot = undefined;
    }
    this.drag = drag;
    if (!this.motion) return this.begin();
    this.show(); // it may have taken the arm from a stored position, and whoever asks shall know at once
    return true;
  }
  /** Walking on a curve that a pointer draws on the lidar picture. */
  steer(curve: Curve, from = ''): boolean {
    if (from) this.take.cancel();
    if (from && this.steering && from !== this.steerFrom) return false;
    if (!this.steering) {
      if (!from) return false;
      const no = this.blocked('walk-drag') || (this.seeing ? '' : PAUSED);
      if (no) {
        this.robot.note(no);
        return false;
      }
      this.run = null;
      this.steerFrom = from;
    }
    this.steering = curve;
    return this.motion !== null || this.begin();
  }
  get isSteering() {
    return this.steering !== null;
  }

  // ---------------------------------------------------------------- the wish

  private begin(): boolean {
    if (!this.motion) {
      const motion: Motion = { doing: '', next: () => this.next() };
      this.tickAt = this.now() - 50;
      this.motion = motion; // before move(), which asks for the first wish at once
      if (!this.robot.move(motion)) {
        this.motion = null;
        this.forget();
        this.robot.note('The robot is busy. Try again in a moment.');
        this.show();
        return false;
      }
    }
    this.show();
    return true;
  }
  private limit(text: string) {
    this.limited = text;
    this.limitAt = this.now();
  }
  /** What is on, for the page. */
  private show() {
    const on = [...this.held.keys(), ...(this.run ? [this.run.id] : []), ...[...this.going.values()].map((g) => g.id)]; // prettier-ignore
    const next: Shown = {
      on,
      limit: this.now() - this.limitAt < 1500 ? this.limited : '',
      run: this.run && { step: this.run.step, steps: this.run.steps },
      pose: this.going.get('arm')?.id.slice(3) ?? '',
      dragging: this.drag?.what ?? '',
      thumbs: [...this.thumbs.keys()],
      paces: Object.fromEntries([...this.thumbs.keys()].map((stick) => [stick, this.paceOf(stick)])),
      ...this.chosen,
      speed: this.speedNow(),
      chosen: this.chosen.speed,
    };
    if (JSON.stringify(next) === JSON.stringify(this.shown)) return;
    this.shown = next;
    this.changed();
  }

  private speedNow(): Speed {
    const { speed } = this.chosen;
    if (!this.walks || SHARE[speed] < SHARE[this.used]) this.used = speed;
    return this.shift ? 'Fast' : this.used;
  }
  /** Backward, and with the hand close to the floor, it walks slowly whatever is asked for. */
  private share(slowly: boolean, speed: Speed): number {
    const q = this.angles();
    const low = !!q && !!this.hand && !!this.around && handLow(this.hand, q, this.around.body);
    if (low && (!this.limited || this.limited === CLOSE)) this.limit(CLOSE);
    return slowly || low ? SHARE.Slow : SHARE[speed];
  }

  /** The wish of this moment; null when nothing is on any more. */
  private next(): Wish | null {
    const now = this.now();
    const dt = between((now - this.tickAt) / 1000, [0.01, 0.1]);
    this.tickAt = now;
    this.movedAt = now;
    this.unseen();
    const axis = new Map<Axis, number>();
    const add = (a: Axis, way: number) => axis.set(a, (axis.get(a) ?? 0) + way);
    let since = now;
    // A joystick reaches the full speed by itself: how far it is pushed says how fast. What the keys do has the chosen speed.
    const pushed = this.pushed();
    const chosen = this.speedNow();
    // to a mark on the floor it steps slowly, whatever is chosen for the keys
    const steps = [...this.held].some(([id, h]) => isWalk(id) && h.from === BY_TAKE) ? 'Slow' : chosen;
    const walking = pushed.some(([id]) => isWalk(id)) ? 'Fast' : steps;
    const reaching = pushed.some(([id]) => this.isArm(id)) ? 'Fast' : chosen;
    const key = (id: string) =>
      isWalk(id) ? SHARE[steps] / SHARE[walking] : this.isArm(id) ? HAND[chosen] / HAND[reaching] : 1;
    for (const [id, h] of this.held) {
      const act = this.act(id);
      const over = h.blind && isWalk(id) && now - h.since >= LEAST(id);
      const end = this.atEnd(id);
      if (end) this.limit(end);
      if (over && !h.up) this.robot.note(PAUSED);
      if (!act || over || (h.up && now - h.since >= LEAST(id)) || end) {
        this.held.delete(id);
        continue;
      }
      add(act.axis, act.way * key(id));
      if (isWalk(id)) since = Math.min(since, h.since);
    }
    for (const [id, push] of pushed) {
      const act = this.act(id);
      const end = this.endOf(id);
      if (push.blind && this.needsSight(id) && now - push.since >= LEAST(id)) {
        push.over = true;
        this.robot.note(PAUSED);
      } else if (end) this.limit(end);
      else if (act) add(act.axis, act.way * push.by);
      if (isWalk(id)) since = Math.min(since, this.walks ? this.walksSince : now);
    }
    if (this.run) {
      this.run.step = Math.floor((now - this.run.since) / STEP) + 1;
      const act = this.act(this.run.id);
      if (this.run.step > this.run.steps || !act) this.run = null;
      else add(act.axis, act.way * key(this.run.id));
    }
    const wish: Wish = {};
    this.walk(axis, since, wish, walking);
    if (!this.walks) this.walksSince = now;
    this.walks = wish.velocity !== undefined;
    const way = wish.velocity && ([...limited(wish.velocity, this.info.max_speed), this.lasts(now)] as const);
    this.walkShare *= wish.velocity && way ? Math.hypot(way[0], way[1], way[2]) / Math.hypot(...wish.velocity) : 0;
    const pose = this.lead(axis, dt);
    if (pose) wish.pose = pose;
    const joints = this.reach(axis, dt, now, reaching);
    if (joints) wish.joints = joints;
    if (now - this.limitAt > 1500) this.limit('');
    this.show();
    if (!this.shown.on.length && !this.drag && !this.steering && !this.pushed().length) {
      this.motion = null;
      this.walks = false;
      this.show();
      return null;
    }
    // whoever walks sees that first, whatever else moves
    const on = [...this.shown.on, ...pushed.map(([id]) => id)];
    const ids = [...on.filter(isWalk), ...on];
    const doing = this.steering ? (this.steering[0] < 0 ? 'Walking backward' : this.steering[0] ? 'Walking forward' : 'Turning') : (ids.map((id) => this.act(id)?.doing).find(Boolean) ?? (this.going.get('level') || this.drag?.what === 'body' ? BODY : 'Moving the arm')); // prettier-ignore
    this.robot.showMotion(doing, way);
    return wish;
  }
  /** For how many seconds the walk goes on by itself, as far as anybody knows yet: a press may become a click. */
  private lasts(now: number): number {
    if (this.steering) return LOOK;
    const ends = [...this.held].filter(([id]) => isWalk(id)).map(([id, h]) => {
      const least = h.since + LEAST(id);
      if (h.up || h.blind) return least;
      return now - h.since < SHORT ? (h.steps > 1 ? now + h.steps * STEP : least) : Infinity;
    }); // prettier-ignore
    for (const [id, push] of this.pushed()) if (isWalk(id)) ends.push(push.blind ? push.since + LEAST(id) : Infinity);
    if (this.run) ends.push(this.run.since + this.run.steps * STEP);
    return Math.min(LOOK, Math.max(0, Math.round((Math.max(...ends) - now) / 100) / 10));
  }
  private unseen() {
    if (!this.seeing) {
      let some = this.run !== null || this.steering !== null;
      this.run = this.steering = null;
      for (const [id, h] of this.held) if (isWalk(id) && !h.blind) some = this.held.delete(id) || some;
      for (const [id, push] of this.pushed()) if (this.needsSight(id) && !push.blind) some = push.over = true;
      if (some) this.robot.note(PAUSED);
    }
    if (!this.scanning && this.steering) {
      this.steering = null;
      this.robot.note('Lidar paused: use the buttons or keys to walk');
    }
  }

  private walk(axis: Map<Axis, number>, since: number, wish: Wish, speed: Speed) {
    const top = this.info.max_speed ?? [0, 0, 0];
    const ways = (['x', 'y', 'turn'] as const).map((a) => strength(axis, a)) as Curve;
    const parts = this.steering ? (this.steering.map((v, k) => between(v / (FULL[k] ?? 1), [-1, 1])) as Curve) : ways;
    if (!parts.some(Boolean)) return;
    const q = this.armNow();
    const body = this.bodyNow();
    const [low, high] = this.info.pose_limits.height ?? [];
    if (q && body && this.hand && this.around && low !== undefined && high !== undefined) {
      if (sinks(this.hand, q, this.around, body, (low + high) / 2)) {
        this.limit(LEVELS);
        this.run = null;
        return;
      }
    }
    // every walk begins slowly, by a thumb too, so a short press is the same small step at every speed
    const share = (this.walkShare = this.share(parts[0] < 0 || (!this.steering && this.now() - since < SHORT), speed));
    wish.velocity = parts.map((v, k) => v * share * (top[k] ?? 0)) as Curve;
  }

  private lead(axis: Map<Axis, number>, dt: number): Partial<Body> | undefined {
    const drag = this.drag?.what === 'body' ? this.drag.to : undefined;
    const level = this.going.get('level');
    if (!level && !drag && !PARTS.some((k) => axis.has(k))) return undefined;
    const was = this.bodyNow();
    if (!was || !this.around) return undefined;
    const to = { ...was };
    for (const k of PARTS) {
      const limits = this.info.pose_limits[k];
      if (!limits) continue;
      const most = BODY_RATE[k] * dt;
      const goal = level && k !== 'height' ? 0 : drag?.[k];
      const by = goal === undefined ? strength(axis, k) * most : between(goal - was[k], [-most, most]);
      to[k] = by ? between(was[k] + by, limits) : was[k];
    }
    this.body = to;
    const q = this.armNow();
    const hits = this.hand && q ? worse(this.hand, q, q, this.around, to, was) : '';
    if (hits) {
      this.body = was;
      this.limit(`${hits}. Raise the hand first.`);
      this.going.delete('level'); // it must not go on by itself once the hand is raised
    }
    const { body } = this.around;
    const off = Math.abs(body.roll) + Math.abs(body.pitch);
    if (level && !this.body.roll && !this.body.pitch && (off < 0.3 * DEG || this.stuck(level, off, 1.5)))
      this.going.delete('level');
    const pose = this.body;
    return Object.fromEntries(PARTS.filter((k) => this.info.pose_limits[k]).map((k) => [k, pose[k]]));
  }

  private reach(axis: Map<Axis, number>, dt: number, now: number, speed: Speed): Angles | undefined {
    const drag = this.drag?.what === 'hand' ? this.drag : undefined;
    const turned = this.drag?.what === 'wrist' || this.drag?.what === 'tilt' ? this.drag : undefined;
    const line = this.drag?.what === 'line' ? this.drag : undefined;
    const [way, grip] = [this.going.get('arm'), this.going.get('grip')];
    const jogs = [...axis.keys()].some((a) => a in { out: 1, up: 1, tilt: 1, base: 1, wrist: 1 } || a.startsWith('joint:')); // prettier-ignore
    if (!drag && !turned && !line && !way && !grip && !jogs) return undefined;
    const at = this.angles();
    if (!at) return undefined;
    const { hand, around } = this;
    if (!this.arm) {
      this.arm = { ...at }; // from where it was sent last, so that a new press never jumps
      this.trim = this.pointing(at);
      this.level = undefined;
      // not when a turn of this page only comes late: the robot may hold the arm just then
      this.armFrom = now;
      this.rate = 0;
    }
    this.armAt = now;
    this.barred.clear();
    const before = this.arm;
    let q = { ...before };
    const title = (n: string) => jointTitle(this.info, n);
    const one = (name: string | undefined, by: number) => {
      const joint = this.info.joints.find((j) => j.name === name);
      if (!joint || !by) return;
      const to = { ...q, [joint.name]: between((q[joint.name] ?? 0) + by, joint.limits) };
      const hits = hand && around && !joint.opening ? worse(hand, to, q, around) : '';
      if (hits) {
        this.limit(hits);
        this.barred.add(joint.name);
      } else q = to;
    };
    // what goes by itself goes slowly, whatever is chosen: nobody leads it, and hands may be near
    const led = this.dragFrom === BY_TAKE ? dt * GENTLY : dt;
    const lean = turned?.what === 'tilt' ? turned.to : undefined;
    const pushes = (['out', 'up', 'tilt', 'base'] as const).some((a) => axis.has(a));
    if (hand && around && line) {
      // Down to the floor and back: straight, and without tilting. The nearer its end, the slower: what stands there is
      // touched softly. The base turns first, if it must at all.
      const { tip } = chain(hand, q);
      const far = Math.hypot(line.r - tip.r, line.z - tip.z);
      const by = toward(hand, q, line, dt, { pace: Math.min(HAND.Slow, NEAR + far), swing: TURN.Slow });
      if (Math.abs(by.turn) > 1e-5) one(hand.yaw, by.turn);
      else if (far > 1e-5) {
        const next = slide(hand, title, q, { r: by.r, z: by.z }, line.f, around, dt, true);
        const is = { ...at, ...measured(this.info, this.state) };
        for (const [n, sag] of Object.entries(line.sags)) is[n] = (is[n] ?? 0) + sag;
        const ahead = (a: Angles) =>
          Math.hypot(chain(hand, a).tip.r - chain(hand, is).tip.r, chain(hand, a).tip.z - chain(hand, is).tip.z);
        if (next.q && (by.z > 0 || ahead(next.q) < LEADS || ahead(next.q) < ahead(q))) q = next.q;
        if (next.why) this.limit(next.why);
      }
      this.trim = this.trimOf(hand, q);
      this.level = undefined;
    } else if (hand && around && (pushes || drag || lean !== undefined)) {
      const { f, tip } = chain(hand, q);
      const push = { turn: strength(axis, 'base'), r: strength(axis, 'out'), z: strength(axis, 'up') };
      const held = strength(axis, 'tilt') * TURN[speed] * dt;
      // The arc tilts the hand about one place, where the point between the jaws was when the bead was taken. The arm is
      // held back to what the robot reports, joint by joint, which moves that point a little: every step leads it back.
      if (lean === undefined) this.pivot = undefined;
      else this.pivot ??= { r: tip.r, z: tip.z };
      let why = '';
      if (held || lean !== undefined) {
        // no farther ahead of the robot's own hand than it makes good in a quarter of a second: held back later, joint by
        // joint, the point between the jaws would leave its place
        const ahead = lean === undefined ? 0 : Math.abs(f - chain(hand, at).f);
        const tilt = lean === undefined ? held : ahead > LEAN / 4 ? 0 : between(lean - f, [-LEAN * led, LEAN * led]);
        const step = this.pivot ? { r: this.pivot.r - tip.r, z: this.pivot.z - tip.z } : { r: push.r * HAND[speed] * dt, z: push.z * HAND[speed] * dt };
        const next = tilt || Math.hypot(step.r, step.z) > 1e-5 ? slide(hand, title, q, step, f + tilt, around, dt, true) : {};
        q = next.q ?? q;
        why = next.why ?? '';
        const c = chain(hand, q);
        if (tilt && !why && lean === undefined && Math.abs(c.f - f - tilt) > 0.6 * Math.abs(tilt))
          why = `${title(hand.tilts[2])} is at its limit${tilt < 0 ? '. Raise the hand to look farther up.' : ''}`;
        this.trim = this.trimOf(hand, q);
        this.level = undefined;
      } else {
        this.level ??= tip.z;
        const next = drag
          ? lead(hand, title, q, { turn: drag.turn ?? q[hand.yaw] ?? 0, r: drag.r, z: drag.z }, this.trim, around, led)
          : pushed(hand, title, q, push, this.level, this.trim, around, dt, { pace: HAND[speed], swing: TURN[speed] });
        ({ q, why } = next);
        if (push.z || drag) this.level = chain(hand, q).tip.z;
      }
      if (why) this.limit(why + (push.z < 0 && !why.startsWith('The hand') ? '. Lower the body to get farther down.' : ''));
    } // prettier-ignore
    else if (hand) one(hand.yaw, strength(axis, 'base') * TURN[speed] * dt);
    one(hand?.roll, strength(axis, 'wrist') * 1.5 * TURN[speed] * dt);
    const roll = turned?.what === 'wrist' ? turned.to : (drag ?? line)?.roll;
    if (roll !== undefined && hand?.roll)
      one(hand.roll, between(roll - (q[hand.roll] ?? 0), [-HANDLE * led, HANDLE * led]));
    for (const [a, by] of axis)
      if (a.startsWith('joint:')) {
        const name = a.slice(6);
        const opens = this.info.joints.find((j) => j.name === name)?.opening;
        const to = this.pushed().map(([id]) => this.act(id)).find((act) => act?.axis === a && act.to !== undefined)?.to; // prettier-ignore
        const turn =
          between(by, [-1, 1]) *
          dt *
          (opens ? GRIP_RATE * Math.sign(opens[1] - opens[0]) : Math.min(TURN[speed], HAND.Fast / this.armOf(name, q)));
        const left = to === undefined ? Infinity : Math.abs(to - (q[name] ?? 0));
        one(name, between(turn, [-left, left]));
        if (hand && !opens) this.trim = this.trimOf(hand, q);
      }
    if (way) q = this.along(way, q, at, dt);
    if (way) this.trim = 0;
    // A hand that is tilted by its arc is held back above, by its direction. Held back here, joint by joint, the point
    // between its jaws would leave its place, and stay off it when the bead is let go.
    if (lean === undefined) q = this.notFarAhead(q, before, at, dt, now);
    if (grip && this.grip) q = this.jaws(grip, this.grip, q, at, dt);
    this.arm = q;
    this.left = q;
    const sent = Object.keys(q).filter((n) => q[n] !== before[n] || q[n] !== at[n] || (n === this.grip ? grip : way));
    return sent.length ? Object.fromEntries(sent.map((n) => [n, q[n] ?? 0])) : undefined;
  }
  /** How far the hand is from the axis of this joint now, in meters: a hand stretched out goes faster with the same turn. */
  private armOf(name: string, q: Angles): number {
    const { hand } = this;
    if (!hand) return 1e-3;
    const { shoulder, elbow, wrist, tip } = chain(hand, q);
    const at = [shoulder, elbow, wrist][hand.tilts.indexOf(name)];
    const far = at ? Math.hypot(tip.r - at.r, tip.z - at.z) : name === hand.yaw ? Math.abs(tip.r) : 0;
    return Math.max(far, 1e-3);
  }
  private trimOf = (hand: Hand, q: Angles) => {
    const { f, tip } = chain(hand, q);
    return f - arc(hand, tip.r, tip.z);
  };
  /** How far the hand is tilted from its arc, with the arm as it is: as somebody has tilted it, unless something else has moved it since. */
  pointing = (at: Angles): number =>
    this.joints.every((n) => Math.abs((at[n] ?? 0) - (this.left[n] ?? Infinity)) < 5 * DEG) ? this.trim : 0;
  /**
   * All is sent, and the robot has come no nearer for this long. In its own time: that of a simulated robot may go slowly,
   * and then it is on its way all the same.
   */
  private stuck(on: Going, rest: number, seconds: number): boolean {
    const { now = 0 } = this.state ?? {};
    if (rest < on.rest - 1e-4) Object.assign(on, { rest, nearer: now });
    return now - on.nearer > seconds;
  }
  private along(way: Going, q: Angles, at: Angles, dt: number): Angles {
    const [to] = way.way;
    if (!to) return q;
    const far = Math.max(1e-9, ...this.joints.map((n) => Math.abs((to[n] ?? 0) - (q[n] ?? 0))));
    const k = Math.min(1, (POSE_RATE * (way.slowly ? GENTLY : 1) * dt) / far);
    const next = { ...q, ...Object.fromEntries(this.joints.map((n) => [n, mix(q[n] ?? 0, to[n] ?? 0, k)])) };
    // it was clear when it began; since then the body may have come down, or tilted
    const hits = this.hand && this.around ? worse(this.hand, next, q, this.around) : '';
    if (hits) {
      this.going.delete('arm');
      this.limit(hits);
      return q;
    }
    if (k === 1) {
      if (way.way.length > 1) way.way.shift();
      // It ends when the robot says that it is there, and was last told to be. Close to it is not enough: the arm stops
      // where it is, and a wish that was held back (notFarAhead) may still be on its way.
      else if (
        (far < 1e-6 && this.joints.every((n) => Math.abs((to[n] ?? 0) - (at[n] ?? 0)) < DEG / 2)) ||
        this.stuck(way, Math.max(...this.joints.map((n) => Math.abs((to[n] ?? 0) - (at[n] ?? 0)))), 1)
      ) {
        this.going.delete('arm');
      }
    }
    return next;
  }
  /**
   * The robot holds its arm still while its feet come down. A target that ran on meanwhile would make the arm swing after
   * it at full speed. So it is never far ahead of the angles the robot reports: back along the way it came, all joints alike.
   */
  private notFarAhead(q: Angles, before: Angles, at: Angles, dt: number, now: number): Angles {
    const off = (a: Angles, b: Angles) => Math.max(0, ...this.joints.map((n) => Math.abs((a[n] ?? 0) - (b[n] ?? 0))));
    if (off(q, before) < 1e-5) this.armFrom = now; // a hand that is held where it is waits for nothing
    this.rate = Math.max(10 * DEG, this.rate * 0.9, off(q, before) / dt);
    const { delay } = this.robot.view;
    const waits = this.still && now - this.armFrom > ROOM + delay;
    const room = this.rate * (waits ? 0.05 : (ROOM + delay) / 1000);
    const most = off(q, at);
    if (most <= room) return q;
    const { state } = this;
    const steps = this.walks || !!speedNow(state) || !!state?.walking || state?.status === 'settling';
    if (waits && steps && !this.limited) this.limit(REST);
    return { ...q, ...Object.fromEntries(this.joints.map((n) => [n, mix(at[n] ?? 0, q[n] ?? 0, room / most)])) };
  }
  private jaws(grip: Going, name: string, q: Angles, at: Angles, dt: number): Angles {
    const [closed, open] = this.info.joints.find((j) => j.name === name)?.opening ?? [0, 0];
    const closes = grip.to === undefined ? grip.id === 'grip-close' : (grip.to - (q[name] ?? 0)) * (closed - open) > 0;
    const to = grip.to ?? (closes ? closed : open);
    if (grip.stays) {
      grip.stays = false; // it ends with the next wish: this one must be sent
      return { ...q, [name]: to };
    }
    const next = (q[name] ?? 0) + between(to - (q[name] ?? 0), [-GRIP_RATE * dt, GRIP_RATE * dt]);
    if (
      Math.abs((at[name] ?? 0) - to) < 0.01 ||
      (closes && this.state?.gripped) ||
      (Math.abs(next - to) < 1e-6 && this.stuck(grip, Math.abs((at[name] ?? 0) - to), 1.5))
    )
      this.going.delete('grip');
    return { ...q, [name]: next };
  }
}
