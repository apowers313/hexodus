// A robot that is only a program: it answers like the real one and moves like it, for development and tests of the page.
// It follows the rules of the guard as far as the page can see them. It is no model of physics.
import { existsSync, readFileSync } from 'node:fs';
import type { RobotInfo } from '../src/contract/http.ts';
import type { LiveIn, Wish } from '../src/contract/live.in.ts';
import type {
  ControlEnd,
  Event,
  Holder,
  Party,
  Permission,
  Result,
  State,
  StopRecord,
} from '../src/contract/live.out.ts';
import { type Drawn, outward, place, readUrdf, type Shape, withModel } from '../src/robot/shape.ts';
import { Gait, type GaitFile } from './gait.ts';
import { type Block, SIDE } from './block.ts';
import { inRoom, isFree, look, type Stand, type Thing, turn } from './room.ts';

interface Keyframe {
  seconds: number;
  joints: Record<string, number>;
}
interface RobotFile {
  name: string;
  title: string;
  rounds_per_second: number;
  joint: { name: string; title: string; number: number; limits: [number, number]; speed: number; group: string; direct: boolean; words?: [string, string]; temperature?: { warn: number; lie_down: number }; gripper?: { closed: number; open: number } }[];
  leg: (GaitFile['leg'][number] & { name: string; title: string })[];
  pair_limit?: GaitFile['pair_limit'];
  body: { outline: [number, number][]; max_tilt: number; step_cycle?: number; max_speed?: { x: number; y: number; turn: number }; pose?: RobotInfo['pose_limits'] };
  pose_list: Record<string, Keyframe[]>;
  limb_pose: Record<string, Record<string, number>>;
  limb_pose_title: Record<string, string>;
  sensor: { name: string; title: string; kinds: string[]; frame: string; rate: number; blind: [number, number][] }[];
  power: Record<string, { battery: boolean; refuse_walk?: number; lie_down?: number; unlock?: number; charge?: [number, number][] }>;
  texts: Record<string, string>; places?: RobotInfo['places'];
} // prettier-ignore

const METAL: Thing['color'] = [0.62, 0.64, 0.66];
export interface Client {
  id: number;
  kind: 'page' | 'program' | 'assistant';
  name: string;
  visible: boolean;
  tell: (message: Event) => void;
}
class No extends Error {
  readonly code: string;
  readonly more: Partial<Result>;
  constructor(code: string, more: Partial<Result> = {}) {
    super(code);
    this.code = code;
    this.more = more;
  }
}
const KEPT = 3; // and after which a page has lost control
const NOBODY = 10;
const near = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v));

/** Rounds that a servo is behind its order, as on the real robot: 0.09 s. */
const BEHIND = 3;

export class FakeRobot {
  readonly shape: Shape;
  readonly urdf: string;
  /** what it looks like; a robot without model.json has only the simple shapes */
  readonly drawn: Drawn | undefined;
  readonly looks: Shape;
  dt: number;
  readonly clients = new Map<number, Client>();
  readonly boot = Math.random().toString(16).slice(2, 10);
  /** Radians between the lowest and the highest reading of a servo that stands still. */
  trembles = 0.003;
  info: RobotInfo;
  date = () => new Date();
  now = 1000;
  round = 0;
  status: State['status'] = 'watching';
  posture: State['posture'] = 'lying';
  supply: State['supply'] = 'on';
  playing: State['playing'];
  limp_at = 0.5; // seconds of silence after which nothing moves any more
  last_stop: StopRecord | undefined;
  last_end: ControlEnd | undefined;
  holder: (Holder & { lease: string; heard: number }) | undefined;
  permission: Permission | undefined;
  volts = 11.4;
  tilt: [number, number] = [0.01, 0.03];
  moved: [number, number, number] = [0, 0, 0];
  stand: Stand = { x: 0, y: 0, heading: 0, height: 0.05 };
  gripped = false;
  /** what the gripper can take */
  blocks: Block[] = [];
  temperature: (number | null)[];
  /** what each servo warms or cools to */
  ambient: number[];
  voltage: (number | null)[];
  measured: (number | null)[];
  commanded: (number | null)[];
  holding: boolean[];
  /** servos that do not answer or have let go by themselves */
  silent = new Set<string>();
  failed = new Set<string>();
  /** servos whose angle nobody has read yet */
  unread = new Set<string>();
  mistakes: { file: string; line?: number; path?: string; reason: string; allowed?: string }[] = [];
  /** sensors that have stopped sending, with the time of their last item; `null` for one that is not connected */
  stalled = new Map<string, number | null>();
  stopHistory: { boot: string; now: number; time: string; by: Party; reason: string; part?: string }[] = [];
  onTrial = false;
  /** a command waits for the servos to answer, and others are refused meanwhile */
  waiting = false;
  checksFail = '';

  private readonly file: RobotFile;
  private wish:
    | {
        ends: number;
        velocity: [number, number, number];
        joints: Record<string, number>;
        pose: { height?: number; roll?: number; pitch?: number };
      }
    | undefined;
  private speed: [number, number, number] = [0, 0, 0];
  private play: { frames: Keyframe[]; from: (number | null)[]; at: number; done: () => void } | undefined;
  private settleUntil = 0;
  private stopAfter: (() => void) | undefined;
  nobodySince = 0;
  private levelSince = 0;
  private armed = false;
  /** what was asked for when the page wanted to turn motors off, and how things stood then */
  private off: { code: string; until: number; about: string } | undefined;
  private asked: { client: number; until: number } | undefined;
  private readonly gait: Gait | undefined;
  /** the orders of the last rounds, the oldest first */
  private orders: (number | null)[][] = [];
  /** of each joint: when it was read last, and its angle then. Nothing: it is read just when somebody asks */
  /** of some joints: so far from its order each stands, as one that carries weight does */
  sags: Record<string, number> = {};
  private reads: ([taken: number, is: number | null] | undefined)[] = [];
  private leases = 0;
  private hotLock = false;
  private emptyLock = false;

  constructor(folder: URL) {
    this.file = JSON.parse(readFileSync(new URL('robot.json', folder), 'utf8')) as RobotFile;
    this.urdf = readFileSync(new URL('robot.urdf', folder), 'utf8');
    this.shape = readUrdf(this.urdf);
    const model = new URL('model.json', folder);
    this.drawn = existsSync(model) ? (JSON.parse(readFileSync(model, 'utf8')) as Drawn) : undefined;
    this.looks = this.drawn ? withModel(this.shape, this.drawn) : this.shape;
    const { file } = this;
    this.dt = 1 / file.rounds_per_second;
    if (file.leg.length && file.leg.every((leg) => leg.joints.length === 3)) this.gait = new Gait(file);
    const power = Object.values(file.power).find((p) => p.battery) ?? { battery: false };
    const { body } = file;
    const top = body.max_speed;
    const walks = top !== undefined;
    this.info = {
      name: 'robot-7f3a', title: file.title, release: '0.4.1', interface: '1.0', board: 'Jetson Nano', round_seconds: this.dt,
      ...(top && { max_speed: [top.x, top.y, top.turn] as [number, number, number] }),
      gaits: [],
    max_tilt: body.max_tilt,
      lie_down_after: NOBODY,
      ...(power.battery && { battery: { warning: 10, refuse_walk: power.refuse_walk ?? 0, lie_down: power.lie_down ?? 0, unlock: power.unlock ?? 0 } }),
      joints: file.joint.map((j) => ({
        name: j.name, title: j.title, servo: j.number, limits: j.limits, speed: j.speed, group: j.group, direct: j.direct,
        ...(j.gripper && { opening: [j.gripper.closed, j.gripper.open] as [number, number] }),
        ...(j.temperature && { temperature: [j.temperature.warn, j.temperature.lie_down] as [number, number] }),
        ...(j.words && { words: j.words }),
      })),
      legs: file.leg.map(({ name, title, joints, hip_at }) => ({ name, title, joints, hip_at })),
      actions: ['stand', 'lie_down', ...(walks ? (['walk'] as const) : []), ...(body.pose ? (['pose'] as const) : []), ...(file.joint.some((j) => j.direct) ? (['joints'] as const) : []), ...(file.joint.some((j) => j.gripper) ? (['gripper'] as const) : [])],
      pose_limits: body.pose ?? {}, poses: file.limb_pose, pose_titles: file.limb_pose_title,
      sensors: file.sensor.map(({ name, title, kinds, frame, rate, blind }) => ({ name, title, kinds, frame, rate, ...(blind.length && { blind }) })),
      outline: body.outline, texts: file.texts, places: file.places,
    }; // prettier-ignore
    const all = file.joint;
    const lying = this.endOf('lie_down');
    this.measured = all.map((j) => lying[j.name] ?? 0);
    this.commanded = all.map(() => null);
    this.holding = all.map(() => false);
    this.ambient = all.map((_, i) => 29 + (i % 3));
    this.temperature = all.map((j, i) => (j.temperature ? (this.ambient[i] ?? 30) : null));
    this.voltage = all.map(() => 11.5);
    this.settle();
  }

  // ---------------------------------------------------------------- what tests and scenarios turn

  index = (joint: string) => this.info.joints.findIndex((j) => j.name === joint);
  /** Angles at the end of a stored list of poses. */
  private endOf(list: string): Record<string, number> {
    return Object.assign({}, ...(this.file.pose_list[list] ?? []).map((f) => f.joints)) as Record<string, number>;
  }
  heat(joint: string, celsius: number) {
    const i = this.index(joint);
    this.temperature[i] = this.ambient[i] = celsius;
  }
  /** Stands at once, with nobody in control yet. */
  standNow() {
    const pose = this.endOf('stand');
    this.measured = this.info.joints.map((j, i) => pose[j.name] ?? this.measured[i] ?? 0);
    this.commanded = [...this.measured];
    this.still();
    this.holding = this.holding.map(() => true);
    this.posture = 'standing';
    this.status = 'watching';
    this.nobodySince = this.now;
    this.ambient = this.ambient.map((_, i) => 44 + ((i * 7) % 12));
    this.temperature = this.info.joints.map((j, i) => (j.temperature ? (this.ambient[i] ?? null) : null));
    this.voltage = this.voltage.map(() => 11.3);
    this.settle();
  }
  poseNow = (pose: string) => this.put(this.info.poses[pose] ?? {});
  /** These joints are there at once, and ordered to be. */
  put(joints: Record<string, number>) {
    for (const [name, at] of Object.entries(joints))
      this.measured[this.index(name)] = this.commanded[this.index(name)] = at;
    this.still();
  }
  limpNow() {
    this.holding = this.holding.map(() => false);
    this.commanded = this.commanded.map(() => null);
    this.still();
    this.posture = 'lying';
    this.armed = false;
    this.play = undefined;
    this.playing = undefined;
    if (this.status !== 'stopped') this.status = 'watching';
    this.settle();
  }
  fail(joint: string) {
    this.failed.add(joint);
    this.holding[this.index(joint)] = false;
    this.latch({ kind: 'guard', name: 'guard' }, 'joint_silent', joint);
  }
  /** Stop with the button on the robot. */
  button() {
    this.latch({ kind: 'button', name: 'button' }, 'robot_button');
  }
  tip(roll: number, pitch: number) {
    this.tilt = [roll, pitch];
  }

  // ---------------------------------------------------------------- time

  tick() {
    this.now += this.dt;
    this.round += 1;
    const { now } = this;
    if (this.holder && this.holder.kind !== 'ros') {
      const quiet = now - this.holder.heard;
      if (quiet > (this.holder.kind === 'page' ? KEPT : this.limp_at)) this.endControl('silent');
      else if (quiet > this.limp_at && this.status === 'moving') this.silence();
    }
    if (this.permission && now > this.permission.until) this.endPermission('permission_ended');
    if (this.asked && now > this.asked.until) this.endAsk('timeout');
    if (this.tilt.some((v) => Math.abs(v) > this.info.max_tilt)) {
      this.levelSince = now;
      if (this.status !== 'stopped') this.latch({ kind: 'guard', name: 'guard' }, 'tilted');
    }
    this.warmth();
    if (this.supply !== 'on') return;
    if (this.play) this.playOn();
    else this.moveOn();
    this.read();
    if (this.status === 'settling' && !this.play && now >= this.settleUntil && !this.gait?.walks) {
      const after = this.stopAfter;
      this.stopAfter = undefined;
      if (after) after();
      else this.status = this.armed ? 'ready' : 'watching';
    }
    const alone = this.isUp() && !this.holder && !this.play && this.status !== 'stopped' && this.status !== 'settling';
    if (!alone) this.nobodySince = now;
    else if (now - this.nobodySince > this.info.lie_down_after)
      this.beginLieDown({ kind: 'guard', name: 'guard' }, 'nobody');
  }
  private isUp = () => this.holding.some(Boolean);
  private stands = () => this.posture === 'standing' && this.isUp();

  private warmth() {
    this.info.joints.forEach((_, i) => {
      const [heat, to] = [this.temperature[i], this.ambient[i] ?? 30];
      if (typeof heat === 'number') this.temperature[i] = heat + (to - heat) * this.dt * 0.02;
    });
    const hot = (k: 0 | 1, less = 0) =>
      this.info.joints.some((j, i) => j.temperature && (this.temperature[i] ?? 0) >= j.temperature[k] - less);
    if (hot(1) && !this.hotLock) {
      this.hotLock = true;
      if (this.isUp() && this.status !== 'stopped') this.beginLieDown({ kind: 'guard', name: 'guard' }, 'hot');
    } else if (this.hotLock && !hot(1, 15)) this.hotLock = false;
    const { battery } = this.info;
    if (!battery) return;
    if (this.volts < battery.lie_down && !this.emptyLock) {
      this.emptyLock = true;
      if (this.isUp() && this.status !== 'stopped') this.beginLieDown({ kind: 'guard', name: 'guard' }, 'battery');
    } else if (this.volts >= battery.unlock) this.emptyLock = false;
  }

  private playOn() {
    const { play } = this;
    if (!play) return;
    this.footing = false;
    play.at += this.dt;
    let start = 0;
    let from = play.from;
    for (const frame of play.frames) {
      const to = this.info.joints.map((j, i) => frame.joints[j.name] ?? from[i] ?? 0);
      if (play.at < start + frame.seconds) {
        const part = (1 - Math.cos((Math.PI * (play.at - start)) / frame.seconds)) / 2;
        this.follow(to.map((v, i) => (from[i] ?? v) + (v - (from[i] ?? v)) * part));
        return;
      }
      start += frame.seconds;
      from = to;
    }
    this.follow(from);
    this.play = undefined;
    this.playing = undefined;
    play.done();
  }
  private follow(to: (number | null)[]) {
    this.info.joints.forEach((j, i) => {
      if (!this.holding[i] || this.silent.has(j.name)) return;
      this.commanded[i] = to[i] ?? null;
    });
    this.serve();
  }
  /** Every servo goes where it was ordered to be a moment ago. */
  private serve() {
    this.orders.push([...this.commanded]);
    while (this.orders.length > BEHIND + 1) this.orders.shift();
    this.info.joints.forEach((j, i) => {
      if (!this.holding[i] || this.silent.has(j.name)) return;
      const to = this.orders[0]?.[i] ?? this.commanded[i] ?? this.measured[i] ?? 0;
      this.measured[i] = to + (this.sags[j.name] ?? 0) + (Math.random() - 0.5) * this.trembles;
    });
    this.settle();
    this.grasp();
  }
  /** Jaws that close on the block stop there and hold it. */
  private grasp() {
    const grip = this.info.joints.findIndex((j) => j.opening);
    const tip = place(this.shape, this.seen()).get('gripper_tip');
    const at = this.measured[grip];
    if (!this.blocks.length || !tip || typeof at !== 'number') return;
    const hand = inRoom(this.stand, tip);
    let stop: number | undefined;
    // one that is held is between the jaws alone
    for (const block of this.blocks.find((b) => b.taken) ? this.blocks.filter((b) => b.taken) : this.blocks)
      stop = block.follow(hand, at) ?? stop;
    this.gripped = this.blocks.some((b) => b.taken);
    if (stop === undefined || !this.gripped) return;
    this.measured[grip] = Math.max(at, stop);
    this.commanded[grip] = Math.max(this.commanded[grip] ?? stop, stop - 0.07); // it squeezes, and no more
  }
  /** Every angle by its joint, where it truly is. */
  private seen = () => Object.fromEntries(this.info.joints.map((j, i) => [j.name, this.measured[i] ?? 0]));
  /** What the camera can see that is no part of the room: the gripper, and the block. */
  things(): Thing[] {
    const places = place(this.shape, this.seen());
    const own = this.shape.solids.flatMap(({ link, at, half }) => {
      const to = link.startsWith('gripper') && places.get(link);
      return to ? [{ ...inRoom(this.stand, { at: outward(to, at), turn: to.turn }), half, color: METAL }] : [];
    });
    const half = SIDE / 2;
    return [
      ...own,
      ...this.blocks.map(({ place }): Thing => ({ ...place, half: [half, half, half], color: [0.85, 0.3, 0.12] })),
    ];
  }
  /** Where a sensor sits, by the name of its frame. */
  seat = (frame: string) => place(this.shape, this.seen()).get(frame);
  /** It was put somewhere at once, and everybody knows where. */
  private still() {
    this.orders = [];
    this.reads = [];
    this.footing = false;
  }
  /** The servos are read one after another: each of a leg about every 0.13 s, one of the arm every 0.2 s. */
  private read() {
    this.info.joints.forEach((j, i) => {
      const turn = j.direct ? 6 : 4;
      if (!this.reads[i] || i % turn === this.round % turn) this.reads[i] = [this.now, this.measured[i] ?? null];
    });
  }
  /** The height of the body follows from the lowest foot. */
  private settle() {
    if (!this.info.legs.length) return;
    this.stand.height = Math.max(0.035, -Math.min(...[...place(this.shape, this.seen()).values()].map((p) => p.at[2])));
  }

  /** The robot names every angle of the arm with what it does, also while nobody moves the arm. */
  private armNow = () =>
    Object.fromEntries(this.info.joints.flatMap((j, i) => (j.direct ? [[j.name, this.commanded[i] ?? 0]] : [])));
  /** when the last step has ended */
  private downAt = 0;
  private moveOn() {
    if (this.downAt && this.now > this.downAt + 0.1 && !this.gait?.walks) {
      this.downAt = 0;
      this.wish = undefined;
      if (this.status === 'moving') this.status = 'ready';
    }
    if (this.wish && this.now > this.wish.ends) {
      this.silence();
    }
    const angles = this.walkOn(this.wish?.velocity ?? [0, 0, 0]);
    const [vx, vy, w] = this.speed;
    const { stand } = this;
    if (vx || vy || w) {
      const way = stand.heading + (w * this.dt) / 2;
      stand.heading += w * this.dt;
      const [c, s] = [Math.cos(way), Math.sin(way)];
      const [ahead, left] = [(vx * c - vy * s) * this.dt, (vx * s + vy * c) * this.dt];
      if (isFree(stand.x - left, stand.y + ahead)) {
        stand.x -= left;
        stand.y += ahead;
      }
      this.moved = [this.moved[0] + ahead, this.moved[1] + left, this.moved[2] + w * this.dt];
    }
    if (!this.isUp()) return;
    this.info.joints.forEach((j, i) => {
      if (!this.holding[i] || this.silent.has(j.name)) return;
      let at = this.commanded[i] ?? this.measured[i] ?? 0;
      const want = this.wish?.joints[j.name];
      if (want !== undefined) at += near(want - at, -j.speed * this.dt, j.speed * this.dt);
      const [low, high] = j.limits;
      const leg = angles[j.name];
      this.commanded[i] = leg === undefined || Number.isNaN(leg) ? at : Math.max(low, Math.min(high, leg));
    });
    this.serve();
  }
  /** the gait knows where the feet stand */
  private footing = false;
  /** One round of the legs: they walk, or the body moves over feet that stand. */
  private walkOn(velocity: [number, number, number]): Record<string, number> {
    const { gait, info } = this;
    if (!gait || this.posture !== 'standing' || !this.isUp()) {
      this.body = undefined; // it stands up as at first
      this.footing = false;
      this.speed = [0, 0, 0];
      return {};
    }
    const names = info.legs.flatMap((leg) => leg.joints);
    if (!this.footing) {
      this.footing = true;
      const angles = names.map((name) => this.commanded[this.index(name)] ?? this.measured[this.index(name)] ?? 0);
      this.body = [gait.reset(angles), 0, 0];
    }
    const next = gait.next(velocity, this.lean());
    this.speed = gait.walks ? gait.velocity : [0, 0, 0];
    return Object.fromEntries(names.map((name, i) => [name, next[i] ?? NaN]));
  }
  /** Height, roll and pitch of the body over the feet, on the way to what was asked for. */
  private body: [number, number, number] | undefined;
  private lean(): [number, number, number] {
    const pose = this.wish?.pose;
    this.body ??= [0, 0, 0];
    if (!pose) return this.body;
    const [h, roll, pitch] = this.body;
    const go = (at: number, to = at, rate = 0) => at + near(to - at, -rate * this.dt, rate * this.dt);
    this.body = [go(h, pose.height, 0.1), go(roll, pose.roll, 0.6), go(pitch, pose.pitch, 0.6)];
    if (pose.roll !== undefined || pose.pitch !== undefined) this.tilt = [this.body[1], this.body[2]];
    return this.body;
  }

  // ---------------------------------------------------------------- the rules

  private event(what: string, more: Partial<Event> = {}) {
    const event: Event = { now: this.now, t: 'event', round: this.round, what, ...more };
    for (const client of this.clients.values()) client.tell(event);
  }
  private rest(seconds: number) {
    this.status = 'settling';
    this.settleUntil = this.now + seconds;
  }
  endControl(reason: string, by?: Party) {
    const { holder } = this;
    if (!holder) return;
    const who = { kind: holder.kind, name: holder.name };
    this.last_end = { now: this.now, who, reason, ...(by && { by }) };
    this.holder = undefined;
    this.silence();
    this.event('control_ended', { client: holder.client, by: by ?? who, reason });
    if (this.permission?.client === holder.client && reason !== 'silent') this.endPermission(reason);
  }
  /** It comes to rest, and nothing moves before somebody allows it again. Who is in control stays so. */
  silence() {
    this.armed = false;
    this.wish = undefined;
    if (this.status === 'moving') this.rest(0.4);
    else if (this.status === 'ready') this.status = 'watching';
    if (this.playing === 'stand') {
      // halted at once it still lies, and holds
      const far = (v: number | null, i: number) => Math.abs((this.measured[i] ?? 0) - (v ?? 0)) > 0.25;
      if (this.play?.from.some(far)) this.posture = 'other';
      this.play = undefined;
      this.playing = undefined;
      this.status = 'watching';
    }
  }
  private endPermission(reason: string) {
    if (!this.permission) return;
    const { client } = this.permission;
    this.permission = undefined;
    this.event('permission_ended', { client, reason });
    if (this.holder?.client === client) this.endControl('permission_ended');
  }
  private endAsk(reason: string) {
    if (!this.asked) return;
    const { client } = this.asked;
    this.asked = undefined;
    this.event('ask_ended', { client, reason });
  }
  private give(client: Client, reason = '') {
    if (this.holder && this.holder.client !== client.id)
      this.endControl(reason || 'taken_over', { kind: client.kind, name: client.name });
    const lease = `lease${++this.leases}`;
    this.holder = { kind: client.kind, name: client.name, client: client.id, since: this.now, lease, heard: this.now };
    this.event('control_taken', { client: client.id, by: { kind: client.kind, name: client.name } });
    return lease;
  }
  latch(by: Party, reason: string, part?: string) {
    const more = part === undefined ? {} : { part };
    this.last_stop = { round: this.round, now: this.now, by, reason, ...more };
    this.event('stopped', { by, reason, ...more }); // each time, also when it is only repeated
    if (this.status === 'stopped') return;
    this.stopHistory.unshift({ boot: this.boot, now: this.now, time: this.date().toISOString(), by, reason, ...more });
    const moving = this.status === 'moving' || this.play !== undefined;
    this.endControl('stopped', by);
    this.endPermission('stopped');
    this.play = undefined;
    this.playing = undefined;
    this.wish = undefined;
    this.stopAfter = () => {
      this.status = 'stopped';
    };
    if (moving) this.rest(0.5);
    else {
      const after = this.stopAfter;
      this.stopAfter = undefined;
      after();
    }
  }
  private beginLieDown(by: Party, reason?: string) {
    this.endControl(reason ?? 'lay_down', by.kind === 'guard' ? undefined : by);
    const stopped = this.status === 'stopped';
    this.holding = this.info.joints.map((j) => !this.failed.has(j.name));
    this.status = 'lying_down';
    this.playing = 'lie_down';
    this.event('lying_down', { reason: reason ?? 'asked', ...(reason ? {} : { by }) });
    const frames = [...(this.file.pose_list.rest_limb ?? []), ...(this.file.pose_list.lie_down ?? [])];
    this.play = {
      frames, from: [...this.measured], at: 0,
      done: () => {
        this.status = stopped ? 'stopped' : 'watching';
        this.limpNow();
        this.ambient = this.ambient.map((_, i) => 29 + (i % 3));
        this.endPermission('lay_down');
        this.event('lay_down', { reason: reason ?? 'asked' }); // by whom it said when it began
      },
    }; // prettier-ignore
  }
  /** Why an action is refused now; the state carries the same answers. */
  private why(action: string): string | undefined {
    const { status, supply } = this;
    if (status === 'not_known') return 'board_not_known';
    if (this.waiting) return 'busy';
    if (action === 'lock') return this.isUp() && supply !== 'off' ? 'motors_on' : undefined;
    const tilted =
      this.tilt.some((v) => Math.abs(v) > this.info.max_tilt) ||
      (this.levelSince > 0 && this.now - this.levelSince < 2);
    if (action === 'clear_stop') {
      if (status !== 'stopped') return 'not_stopped';
      return tilted ? 'tilted' : undefined;
    }
    if (action === 'motors_off')
      return status !== 'stopped' ? 'not_stopped' : tilted ? 'tilted' : supply === 'off' ? 'supply_off' : undefined;
    if (supply === 'off') return 'supply_off';
    if (tilted) return 'tilted';
    if (this.onTrial) return 'on_trial';
    if (action === 'lie_down') return undefined;
    if (status === 'stopped') return 'stopped';
    if (this.mistakes.length) return 'settings_refused';
    if (this.hotLock) return 'locked_hot';
    if (this.emptyLock) return 'locked_battery';
    if (action === 'joints') return this.isUp() ? undefined : 'wrong_posture';
    if (action === 'walk' || action === 'pose') {
      if (this.posture !== 'standing') return 'wrong_posture';
      if (action === 'walk' && !this.info.max_speed) return 'not_supported';
      if (action === 'walk' && this.info.battery && this.volts < this.info.battery.refuse_walk) return 'locked_battery';
      if (
        action === 'walk' &&
        this.info.joints.some((j, i) => j.temperature && (this.temperature[i] ?? 0) >= j.temperature[0])
      )
        return 'locked_hot';
    }
    return undefined;
  }
  private must(action: string) {
    const code = this.why(action);
    if (code) throw new No(code);
  }

  /** Answers one message of a connection. */
  handle(client: Client, message: LiveIn): Partial<Result> {
    if (this.status === 'not_known' && message.t !== 'stop' && message.t !== 'visible') throw new No('board_not_known');
    const party: Party = { kind: client.kind, name: client.name };
    if ('seen' in message && this.round - message.seen > this.limp_at / this.dt) throw new No('too_old');
    if ('lease' in message && message.lease !== undefined) {
      if (message.lease !== this.holder?.lease)
        throw new No('no_lease', this.last_end && { reason: this.last_end.reason });
      this.holder.heard = this.now;
    }
    switch (message.t) {
      case 'hello':
        return {};
      case 'visible':
        client.visible = message.visible;
        return {};
      case 'keep':
        return {};
      case 'take': {
        if (this.status === 'stopped') throw new No('stopped');
        if (this.holder && this.holder.client !== client.id && !message.from_other)
          throw new No('held_by_other', { holder: this.shownHolder() });
        return { lease: this.give(client) };
      }
      case 'release':
        this.endControl('released');
        return {};
      case 'arm':
        this.must('arm');
        this.commanded = this.commanded.map((v, i) => (this.holding[i] ? (v ?? this.measured[i] ?? null) : null));
        this.armed = true;
        if (this.status === 'watching') this.status = 'ready';
        this.event('armed', { client: client.id });
        return {};
      case 'wish':
        return this.takeWish(message);
      case 'stand': {
        if (!this.armed) throw new No('not_armed');
        this.must('stand');
        if (this.posture === 'standing') return {};
        this.holding = this.info.joints.map((j) => !this.failed.has(j.name));
        this.status = 'moving';
        this.event('standing_up', { client: client.id, by: party });
        const rise = () => {
          this.playing = 'stand';
          this.play = {
            frames: this.file.pose_list.stand ?? [], from: [...this.measured], at: 0,
            done: () => {
              this.posture = 'standing';
              this.status = 'ready';
              this.ambient = this.ambient.map((_, i) => 44 + ((i * 7) % 12));
              this.event('stood_up', { by: party });
            },
          }; // prettier-ignore
        };
        if (this.posture === 'other') {
          const frames = [...(this.file.pose_list.rest_limb ?? []), ...(this.file.pose_list.lie_down ?? [])];
          this.playing = 'lie_down';
          this.play = { frames, from: [...this.measured], at: 0, done: rise };
        } else rise();
        return {};
      }
      case 'lie_down':
        this.must('lie_down');
        if (this.holder && this.holder.client !== client.id)
          throw new No('held_by_other', { holder: this.shownHolder() });
        this.beginLieDown(party);
        return {};
      case 'motors_off': {
        this.must('motors_off');
        const joints = message.joints ?? this.info.joints.map((j) => j.name);
        const unknown = joints.find((j) => this.index(j) < 0);
        if (unknown !== undefined) throw new No('not_supported', { part: unknown });
        const carries = joints.some((j) => j in this.endOf('stand'));
        const about = [this.last_stop?.round, this.posture, ...joints].join();
        if (!message.code) {
          this.off = { code: `off${this.round}`, until: this.now + 60, about };
          return {
            code: this.off.code,
            joints,
            drops: carries && this.posture !== 'lying',
          };
        }
        if (message.code !== this.off?.code || about !== this.off.about || this.now > this.off.until)
          throw new No('too_old', { part: 'code' });
        this.off = undefined;
        for (const joint of joints) {
          this.holding[this.index(joint)] = false;
          this.commanded[this.index(joint)] = null;
        }
        if (!this.isUp()) this.limpNow();
        else if (carries) this.posture = 'other';
        this.event('motors_off', { by: party, ...(message.joints?.[0] && { part: message.joints[0] }) });
        return { joints };
      }
      case 'clear_stop':
        if (this.status === 'stopped' && (this.last_stop?.round ?? 0) > message.seen) throw new No('newer_stop');
        this.must('clear_stop');
        if (this.checksFail)
          throw new No('joint_silent', {
            part: this.checksFail,
            message: `${this.info.joints[this.index(this.checksFail)]?.title ?? ''} not responding. The robot is still stopped.`,
          });
        this.status = 'watching';
        this.event('stop_cleared', { by: party });
        return { lease: this.give(client) };
      case 'stop':
        this.latch(party, message.reason === 'page_stop' ? 'page_stop' : 'asked');
        return {};
      case 'ask':
        this.asked = { client: client.id, until: this.now + 60 };
        this.event('asked', { client: client.id, reason: message.reason });
        return {};
      case 'not_now':
        this.endAsk('not_now');
        return {};
      case 'allow_assistant': {
        const assistant = this.clients.get(message.client);
        if (!assistant) throw new No('bad_message');
        this.endAsk('allowed');
        const lease = this.give(assistant, 'allowed');
        this.permission = { client: assistant.id, until: this.now + 600 };
        this.armed = this.stands();
        if (this.armed) this.status = 'ready';
        this.event('permission_given', { client: assistant.id, by: party, until: this.permission.until });
        assistant.tell({ now: this.now, t: 'event', round: this.round, what: 'control_given', lease });
        return {};
      }
    }
  }
  private takeWish(message: Wish): Partial<Result> {
    const joints = message.joints ?? {};
    const pose = message.pose ?? {};
    const velocity = message.velocity ?? [0, 0, 0];
    const empty = !velocity.some(Boolean) && !Object.keys(joints).length && !Object.keys(pose).length;
    if (empty) {
      // the feet are set down first
      const moving = this.status === 'moving' && !this.play;
      if (moving) this.downAt ||= this.now + 0.3;
      this.wish = moving ? { velocity, pose, joints, ends: Infinity } : undefined;
      return {};
    }
    if (!this.armed) throw new No('not_armed'); // and not why: that is the answer to `arm`
    if (velocity.some(Boolean) && this.status !== 'moving') this.must('walk');
    if (Object.keys(pose).length) this.must('pose');
    if (Object.keys(joints).length) this.must('joints');
    for (const [name, at] of Object.entries(joints)) {
      const joint = this.info.joints[this.index(name)];
      if (!joint?.direct) throw new No('not_supported', { part: name });
      if (at < joint.limits[0] - 1e-6 || at > joint.limits[1] + 1e-6)
        throw new No('outside_limits', { part: name, allowed: joint.limits });
    }
    for (const [name, at] of Object.entries(pose) as [keyof RobotInfo['pose_limits'], number][]) {
      const allowed = this.info.pose_limits[name];
      if (!allowed) throw new No('not_supported', { part: name });
      if (at < allowed[0] - 1e-6 || at > allowed[1] + 1e-6) throw new No('outside_limits', { part: name, allowed });
    }
    const top = this.info.max_speed ?? [0, 0, 0];
    const over = Math.max(1, Math.hypot(...velocity.map((v, k) => (v ? v / (top[k] || Infinity) : 0))));
    const taken = velocity.map((v) => v / over) as [number, number, number];
    this.wish = { velocity: taken, joints, pose, ends: this.now + (message.within ?? this.limp_at) };
    this.downAt = 0;
    this.status = 'moving';
    return { velocity: taken };
  }
  /** The refusal of a message as a result, or what it did. */
  answer(client: Client, message: LiveIn): Result {
    const head = { now: this.now, t: 'result' as const, ...(message.id !== undefined && { id: message.id }) };
    try {
      return { ...head, ok: true, ...this.handle(client, message) };
    } catch (error) {
      if (!(error instanceof No)) throw error;
      return { ...head, ok: false, error: error.code, ...error.more };
    }
  }
  leave(client: Client) {
    this.clients.delete(client.id);
    if (this.holder?.client === client.id) this.endControl('closed');
    if (this.asked?.client === client.id) this.endAsk('gone');
  }

  private shownHolder(): Holder | undefined {
    if (!this.holder) return undefined;
    const { kind, name, client, since } = this.holder;
    return { kind, name, client, since };
  }
  private warnings(): State['warnings'] {
    const { info } = this;
    const list: State['warnings'] = [];
    info.joints.forEach((j, i) => {
      const heat = this.temperature[i];
      if (j.temperature && typeof heat === 'number') {
        if (heat >= j.temperature[1] || (this.hotLock && heat >= j.temperature[1] - 15))
          list.push({ code: 'servo_hot', part: j.name, value: heat });
        else if (heat >= j.temperature[0]) list.push({ code: 'servo_warm', part: j.name, value: heat });
      }
      if (this.failed.has(j.name)) list.push({ code: 'motor_off', part: j.name });
    });
    const { battery } = info;
    if (battery && this.emptyLock) list.push({ code: 'battery_empty', value: this.volts });
    else if (battery && this.volts < battery.refuse_walk) list.push({ code: 'battery_low', value: this.volts });
    else if (battery && (this.charge() ?? 100) < (battery.warning ?? 0))
      list.push({ code: 'battery_warning', value: this.charge() });
    if (this.supply === 'off') list.push({ code: 'supply_off' });
    if (this.mistakes.length) list.push({ code: 'settings_refused' });
    if (this.onTrial) list.push({ code: 'on_trial' });
    if (this.status === 'not_known') list.push({ code: 'board_silent' });
    if (this.tilt.some((v) => Math.abs(v) > info.max_tilt)) list.push({ code: 'tilted' });
    return list;
  }
  state(): State {
    const { now } = this;
    const actions = ['arm', 'walk', 'pose', 'joints', 'stand', 'lie_down', 'motors_off', 'clear_stop', 'lock'];
    const cannot = Object.fromEntries(actions.flatMap((a) => { const code = this.why(a); return code ? [[a, code]] : []; })); // prettier-ignore
    const dark = this.status === 'not_known';
    const up = this.holding.filter(Boolean).length;
    const values = <T>(list: (T | null)[]) =>
      list.map((v, i) =>
        dark || this.supply === 'off' || this.silent.has(this.info.joints[i]?.name ?? '') ? null : v,
      );
    const waited = now - this.nobodySince;
    const alone = this.isUp() && !this.holder && !this.play && !['stopped', 'settling'].includes(this.status);
    const holder = this.shownHolder();
    return {
      now, t: 'state', round: this.round, status: this.status,
      force: dark ? 'not_known' : up === 0 ? 'limp' : up === this.holding.length ? 'holding' : 'mixed',
      posture: dark ? 'not_known' : this.posture, supply: dark ? 'not_known' : this.supply, tilt: this.tilt,
      ...(this.playing && { playing: this.playing }), ...(holder && { holder }), ...(this.last_end && { last_end: this.last_end }),
      ...(this.permission && { permission: this.permission }), ...(this.last_stop && { last_stop: this.last_stop }),
      warnings: this.warnings(), cannot,
      ...(alone && waited > 1 && { lie_down_in: Math.max(0, this.info.lie_down_after - waited) }),
      battery: this.info.battery ? { voltage: this.volts, judged: this.volts, ...(this.charge() !== undefined && { charge: this.charge() }), taken: now - 0.3 } : {},
      imu: Array.from({ length: 5 }, (_, i) => [now - i * 0.02, 0.01, -0.02, 0, 0.1, -0.05, 9.81] as [number, number, number, number, number, number, number]),
      ...(this.wish && this.status === 'moving' && { wish: { velocity: this.wish.velocity, pose: this.wish.pose, joints: { ...this.armNow(), ...this.wish.joints }, within: 0.5 } }),
      moved: this.moved, gripped: this.gripped,
      commanded: values(this.commanded), measured: values(this.measured.map((v, i) => this.reads[i]?.[1] ?? v)).map((v, i) => (this.unread.has(this.info.joints[i]?.name ?? '') ? null : v)), taken: values(this.measured.map((_, i) => this.reads[i]?.[0] ?? now)),
      temperature: values(this.temperature), voltage: values(this.voltage), health_taken: values(this.temperature.map((_, i) => now - (i % 16) / 10)),
      holding: values(this.holding), counters: {},
    }; // prettier-ignore
  }

  /** As the safety program tells it, only without its patience. */
  private charge(): number | undefined {
    const table = Object.values(this.file.power).find((p) => p.battery)?.charge;
    if (!table || this.supply === 'off') return undefined;
    if (this.emptyLock) return 0;
    const i = table.findIndex(([volts]) => volts > this.volts);
    const [low, high] = [table[i - 1], table[i]];
    if (!high) return 100;
    if (!low) return 1;
    return Math.max(1, Math.round(low[1] + ((high[1] - low[1]) * (this.volts - low[0])) / (high[0] - low[0])));
  }

  // ---------------------------------------------------------------- what the sensors see

  private pictures = new Map<string, { at: number; parts: Map<string, Buffer> }>();
  /** The newest item of a sensor; drawn at most as often as the sensor would give one, pictures five times a second: each takes 50 ms. */
  item(sensor: RobotInfo['sensors'][number]): { at: number; parts: Map<string, Buffer> } | undefined {
    const stalled = this.stalled.get(sensor.name);
    const old = this.pictures.get(sensor.name);
    if (stalled === null) return undefined;
    if (
      old &&
      (stalled !== undefined ||
        this.now - old.at < 0.99 / Math.min(sensor.rate, sensor.kinds.includes('color') ? 5 : 30))
    )
      return old;
    const seat = this.seat(sensor.frame);
    if (!seat) return undefined;
    const parts = new Map<string, Buffer>();
    if (sensor.kinds.includes('scan')) parts.set('scan', turn(this.stand, seat, sensor.blind ?? [], 500, this.round));
    if (sensor.kinds.includes('color')) {
      const color = look(this.stand, seat, this.round, this.things());
      parts.set('color', color);
    }
    const made = { at: stalled ?? this.now, parts };
    this.pictures.set(sensor.name, made);
    return made;
  }
}
