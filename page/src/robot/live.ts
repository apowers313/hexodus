// The one connection for state and commands: control, moves while pressed, Stop, and how slow the connection is.
import type { LiveIn } from '../contract/live.in.ts';
import type { Event, LiveHelloAnswer, LiveOut, Result, State, WishInForce } from '../contract/live.out.ts';
import type { Way } from './way.ts';
import { walkingWords } from './words.ts';

type Without<T> = T extends unknown ? Omit<T, 'v' | 'id'> : never;
/** A message as the callers write it; number and version are added on the way out. */
export type Command = Without<LiveIn>;
export type Wish = Partial<Omit<WishInForce, 'within'>>;

/** What the pressed controls ask for. `next` gives the wish of this moment; null when nothing is on any more. */
export interface Motion {
  doing: string;
  /** where it walks */
  way?: Way;
  next: () => Wish | null;
}

export interface View {
  /** first: nothing received yet; trying: a new connection is being opened */
  link: 'first' | 'on' | 'lost' | 'trying';
  /** the web program answers, the safety program does not */
  guardSilent: boolean;
  hello?: LiveHelloAnswer;
  state?: State;
  /** the state came to rest because of a stop, not because a wish ended */
  stopping: boolean;
  /** the usual time for a message and its answer in the last 5 s, milliseconds */
  delay: number;
  /** the robot cannot be driven, or hardly: answers usually take too long, or the connection broke off more than once in half a minute */
  weak: boolean;
  /** what became of a press on Stop that the robot has not confirmed */
  stop: '' | 'sent' | 'wait' | 'fail';
  /** the details of the line are open: by a click, or because the robot stopped itself or cannot be heard */
  panel: boolean;
  /** why the robot takes no connection from this window, in its own words */
  full: string;
  clearing: '' | 'Clearing...' | 'Checking servos...';
  clearFailed: { text: string; part?: string } | null;
  inControl: boolean;
  motion: Motion | null;
  /** what the robot was last seen doing while it moves; the feet are still set down after the command has ended */
  doing: string;
  /** this page gave up control because it was hidden, and has not had it since */
  left: boolean;
  asked: { client: number; reason: string } | null;
  note: { text: string; id: number } | null;
}

export interface Socket {
  readyState: number;
  bufferedAmount: number;
  onopen: (() => void) | null;
  onmessage: ((event: { data: unknown }) => void) | null;
  onclose: (() => void) | null;
  send: (text: string) => void;
  close: () => void;
}
export interface Outside {
  connect: () => Socket;
  /** asks by HTTP whether the robot answers */
  answers: () => Promise<boolean>;
  /** Stop as a request of its own. Tells whether the safety program is silent. */
  postStop: () => Promise<{ guardSilent: boolean }>;
  signedOut: () => void;
  /** connected again after the connection was lost */
  onBack?: () => void;
  onEvent?: (event: Event) => void;
  onState?: (state: State) => void;
  onRefusal?: (result: Result) => void;
  /** control was lost while a motion control was pressed */
  onLostWhileMoving?: () => void;
  /** a sentence for a refused command */
  sentence: (result: Result) => string;
  now?: () => number;
}

/** From how many dBm on and under how many milliseconds. To be tuned on the robot. */
const STEPS = [[4, -60, 100], [3, -70, 200], [2, -80, 300]] as const; // prettier-ignore
const SIGNAL = ['No connection', 'Poor', 'Weak', 'Good', 'Strong'] as const;
/** One sign for the connection: the worse of how well the robot receives the Wi-Fi and how long it takes to answer. */
export function signalOf({ link, delay }: Pick<View, 'link' | 'delay'>, strength?: number) {
  const wifi = strength === undefined ? 4 : (STEPS.find(([, least]) => strength >= least)?.[0] ?? 1);
  const time = STEPS.find(([, , most]) => delay < most)?.[0] ?? 1;
  const level = link === 'on' ? Math.min(wifi, time) : 0;
  const limit = wifi < time ? 'Wi-Fi strength' : time < wifi ? 'Latency' : 'Both';
  return { level, word: SIGNAL[level as 0], limitedBy: level === 4 || level === 0 ? undefined : limit };
}

export const TICK = 50;
const SILENCE = 1000; // no message for this long: the page says that the connection is lost
const KEPT = 3000; // and for this long: a new one is opened. The robot keeps control for this page as long.
const STILL_SENDING = 500;
const NOT_CONFIRMED = 2000;
const REST = 3000; // the longest time an ending can take, with room
const WAITS = [1000, 2000, 4000, 8000, 15000];
const TOO_SLOW = 500; // the robot has come to rest by then
const BREAKS = 30_000;
const PAUSED = 'Paused: the connection dropped for a moment. Press again.';
const OPEN = 1;

const VOID: Result = { t: 'result', now: 0, ok: false };
const EMPTY: View = {
  link: 'first',
  guardSilent: false,
  stopping: false,
  delay: 0,
  weak: false,
  stop: '',
  panel: false,
  full: '',
  clearing: '',
  clearFailed: null,
  inControl: false,
  motion: null,
  doing: '',
  left: false,
  asked: null,
  note: null,
};

export class Live {
  view: View = EMPTY;
  private readonly outside: Outside;
  private readonly watchers = new Set<() => void>();
  private readonly now: () => number;
  private socket: Socket | null = null;
  private timer: ReturnType<typeof setInterval> | undefined;
  private retryAt = 0;
  private tries = 0;
  private attempt = 0;
  private openedAt = 0;
  private heardAt = 0;
  /** when the last message came, whatever was tried since */
  private contactAt = 0;
  /** when the page last ran: what waited while the browser was busy did not wait for the connection */
  private awakeAt = 0;
  /** when the connection was silent for so long that a walk ended */
  private breaks: number[] = [];
  /** the panel as it was before the connection was silent */
  private panelBefore = false;
  private everConnected = false;
  private lease = '';
  private leaseNow = 0;
  private lastId = 0;
  private readonly waiting = new Map<number, { done: (result: Result) => void; until: number }>();
  /** answers to measure: when sent, and the time it took; 0 while it is missing */
  private pings: { id: number; at: number; took: number }[] = [];
  private pingAt = 0;
  private keepAt = 0;
  /** after a control is let go the zero wish is repeated until the robot rests */
  private restFrom = 0;
  private stopAt = 0;
  private stopSentAt = 0;
  private stopNow = 0;
  private settlingFrom = 0;
  private visible = true;
  /** what was asked for before the last Stop, or before the page was hidden, is void when its answer comes */
  private era = 0;
  /** requests to clear a stop that have no answer yet: until then "stopped" may still mean the old stop */
  private clears = 0;
  /** the request to let the robot move that has no answer yet */
  private arming: Promise<Result> | undefined;
  /** the motion that has asked for it: each press asks once */
  private armedFor: Motion | null = null;
  private noteId = 0;

  constructor(outside: Outside) {
    this.outside = outside;
    this.now = outside.now ?? (() => performance.now());
  }

  // ---------------------------------------------------------------- for the page

  readonly subscribe = (watcher: () => void) => {
    this.watchers.add(watcher);
    return () => void this.watchers.delete(watcher);
  };
  readonly get = (): View => this.view;

  /** Seconds since the robot was last heard. */
  get silence(): number {
    return Math.round((this.now() - this.contactAt) / 1000);
  }

  start() {
    this.timer ??= setInterval(() => this.tick(), TICK);
    this.open();
  }
  end() {
    clearInterval(this.timer);
    this.timer = undefined;
    this.drop();
  }

  note(text: string) {
    this.set({ note: { text, id: ++this.noteId } });
  }
  setPanel(panel: boolean) {
    this.set({ panel });
  }

  /** Every press sends Stop, on both roads at once, whatever the page shows. */
  stop() {
    this.era++;
    this.endMotion(false);
    this.restFrom = 0;
    if (this.view.clearing) this.set({ clearing: '' });
    if (this.view.note) this.set({ note: null });
    if (!this.view.stop) {
      this.stopAt = this.now();
      this.stopNow = this.view.state?.now ?? 0;
      this.set({
        stop: this.view.link === 'on' ? 'sent' : 'fail',
        panel: false,
        clearFailed: null,
        guardSilent: false,
      });
    }
    this.sendStop();
  }

  /** Something is pressed. False when it cannot start now. */
  move(motion: Motion): boolean {
    if (!this.lease || this.view.stop || this.view.motion || this.view.link !== 'on') return false;
    if (this.view.weak && this.view.delay > TOO_SLOW) return false;
    this.restFrom = 0;
    this.set({ motion });
    this.sendWish();
    return true;
  }
  /** What it is called now, and the way it walks. */
  showMotion(doing: string, way: Way | undefined) {
    const { motion } = this.view;
    if (!motion || (motion.doing === doing && String(motion.way) === String(way))) return;
    this.set({ motion: Object.assign(motion, { doing, way }) });
  }
  /** The zero wish still goes out, until the robot rests. */
  get resting() {
    return this.restFrom > 0;
  }
  letGo() {
    this.endMotion(true);
  }

  /** Takes control, from another client only when this page shows that one: who presses second learns of the first. */
  async take(): Promise<Result> {
    const { state, hello } = this.view;
    const { era } = this;
    const fromOther = state?.holder !== undefined && state.holder.client !== hello?.client;
    const result = await this.again(() => ({ t: 'take', seen: this.seen(), from_other: fromOther }));
    if (!result.ok) return this.refused(result);
    return this.hold(result, era) ? this.armIfStanding() : VOID;
  }
  async stand(): Promise<Result> {
    const { era } = this;
    if (!this.lease) {
      const taken = await this.command({ t: 'take', seen: this.seen() });
      if (!taken.ok) return this.refused(taken);
      if (!this.hold(taken, era)) return VOID;
    }
    const armed = await this.command({ t: 'arm', lease: this.lease, seen: this.seen() });
    if (era !== this.era) return VOID;
    if (!armed.ok) return this.refused(armed);
    const result = await this.command({ t: 'stand', lease: this.lease, seen: this.seen() });
    return result.ok ? result : this.refused(result);
  }
  /** Gives control back, so that a program of the robot's own can take it. */
  async release(): Promise<void> {
    const { lease } = this;
    this.endMotion(false);
    this.loseControl();
    if (lease) await this.command({ t: 'release', lease });
  }
  async lieDown(): Promise<Result> {
    this.endMotion(false);
    const { era } = this;
    await this.arming; // the robot refuses everything else until it holds
    if (era !== this.era) return VOID; // Stop was pressed meanwhile, and wins
    const lease = this.lease ? { lease: this.lease } : {};
    const result = await this.command({ t: 'lie_down', seen: this.seen(), ...lease });
    return result.ok ? result : this.refused(result);
  }
  /** Moves nothing, and gives this page control in the same step. */
  async clearStop(checksServos: boolean): Promise<Result | undefined> {
    if (this.view.clearing || this.view.stop) return undefined;
    this.set({ clearing: checksServos ? 'Checking servos...' : 'Clearing...', clearFailed: null });
    const { era } = this;
    const stop = this.view.state?.last_stop?.round;
    this.clears++;
    const result = await this.again(
      () => ({ t: 'clear_stop', seen: this.seen() }),
      () => this.view.state?.last_stop?.round === stop, // of a newer one the person has not read yet
    );
    this.clears--;
    if (era !== this.era) {
      if (result.ok) this.hold(result, era);
      return result; // Stop was pressed meanwhile, and wins; or the page was hidden
    }
    if (!result.ok) {
      const text = result.error ? this.outside.sentence(result) : "Couldn't clear the stop. Try again.";
      this.set({ clearing: '', clearFailed: { text, part: result.part }, panel: true });
      return result;
    }
    this.hold(result, era);
    this.set({ clearing: '', panel: false });
    this.note('Stop cleared');
    return this.armIfStanding();
  }
  /** The first of two steps: what would happen, and the code for the second. */
  async askMotorsOff(joints?: string[]): Promise<Result> {
    const result = await this.command({ t: 'motors_off', seen: this.seen(), ...(joints && { joints }) });
    return result.ok ? result : this.refused(result);
  }
  async motorsOff(code: string, joints?: string[]): Promise<Result> {
    const result = await this.command({ t: 'motors_off', seen: this.seen(), ...(joints && { joints }), code });
    return result.ok ? result : this.refused(result);
  }
  async allow(client: number) {
    const result = await this.command({ t: 'allow_assistant', seen: this.seen(), client });
    if (result.ok) this.set({ asked: null });
    else this.refused(result);
  }
  notNow(client: number) {
    this.send({ t: 'not_now', client });
    this.set({ asked: null });
  }
  /** A hidden page shows nobody anything: it lets go and gives control back. */
  setVisible(visible: boolean) {
    if (visible === this.visible) return;
    this.visible = visible;
    if (!visible) {
      this.era++;
      if (this.view.clearing) this.set({ clearing: '' });
      this.endMotion(false);
      if (this.lease) {
        this.send({ t: 'release', lease: this.lease });
        this.set({ left: true });
      }
      this.loseControl();
      if (this.view.stop) this.sendStop();
    } else this.retry(); // whoever comes back does not wait for the next try
    this.send({ t: 'visible', visible });
  }
  /** The browser puts the page away and may bring it back as it was: then it begins with a new connection. */
  leave() {
    this.setVisible(false);
    this.lost();
  }
  retry() {
    if (this.view.stop === 'fail') this.sendStop();
    if (this.view.link !== 'lost') return;
    if (this.socket) this.lost();
    this.open();
  }

  // ---------------------------------------------------------------- inside

  private set(change: Partial<View>) {
    this.view = { ...this.view, ...change };
    for (const watcher of this.watchers) watcher();
  }
  private seen = () => this.view.state?.round ?? this.view.hello?.round ?? 0;

  private send(command: Command, id?: number): boolean {
    if (this.socket?.readyState !== OPEN) return false;
    this.socket.send(JSON.stringify({ ...command, v: 1, ...(id !== undefined && { id }) }));
    return true;
  }
  /** Sends a command and waits for its result. */
  private command(command: Command): Promise<Result> {
    const id = ++this.lastId;
    return new Promise((done) => {
      if (this.send(command, id)) this.waiting.set(id, { done, until: this.now() + 6000 });
      else done(VOID);
    });
  }
  /** Moves nothing: what was only held up on its way is asked again, with what the page knows now. */
  private async again(command: () => Command, still = () => true): Promise<Result> {
    const { era } = this;
    for (let tries = 1; ; tries++) {
      const seen = this.seen();
      const result = await this.command(command());
      if (result.error !== 'too_old' || tries === 3 || era !== this.era || !still()) return result;
      if (seen === this.seen()) await new Promise((done) => setTimeout(done, 2 * TICK));
    }
  }
  private refused(result: Result): Result {
    if (result.error === 'no_lease') this.loseControl();
    if (!this.view.stop) {
      this.note(result.error ? this.outside.sentence(result) : 'Robot not responding. Try again.');
      this.outside.onRefusal?.(result);
    }
    return result;
  }

  /** Keeps the control that a command asked for in `era` has brought, or gives it back at once when that is over. */
  private hold({ lease = '', now }: Result, era: number): boolean {
    if (era !== this.era) {
      this.send({ t: 'release', lease });
      return false;
    }
    this.lease = lease;
    this.leaseNow = now;
    this.set({ inControl: lease !== '', left: false });
    return true;
  }
  private async armIfStanding(): Promise<Result> {
    const nothing: Result = { t: 'result', now: 0, ok: true };
    const state = this.view.state;
    if (!this.lease || state?.posture !== 'standing' || state.force === 'limp') return nothing;
    this.arming ??= this.again(() => ({ t: 'arm', lease: this.lease, seen: this.seen() })).then((result) => {
      this.arming = undefined;
      return result.ok ? result : this.refused(result);
    });
    return this.arming;
  }
  /**
   * The robot did not let itself be moved when this page took control, for example because the connection was held up.
   * Who presses now asks for it again, once for each press. Where a motor is off nobody has asked to switch it on.
   */
  private armFor(motion: Motion): boolean {
    if (this.armedFor === motion) return this.arming !== undefined;
    if (this.view.state?.force !== 'holding') return false;
    this.armedFor = motion;
    void this.armIfStanding().then(({ ok }) => {
      if (!ok && this.view.motion === motion) this.endMotion(false); // it has said why
    });
    return true;
  }
  private loseControl() {
    this.lease = '';
    this.restFrom = 0;
    const moving = this.view.motion !== null;
    if (this.view.inControl || moving) this.set({ inControl: false, motion: null });
    if (moving) this.outside.onLostWhileMoving?.();
  }

  private endMotion(rest: boolean) {
    if (!this.view.motion) return;
    this.set({ motion: null });
    if (rest && this.lease) {
      this.restFrom = this.now();
      this.sendWish();
    }
  }

  /** The robot has come to rest although something is pressed. Only a new press moves it again. */
  private pause() {
    if (!this.view.motion) return;
    this.endMotion(true);
    this.note(PAUSED);
  }

  private sendStop() {
    this.stopSentAt = this.now();
    this.send({ t: 'stop', reason: 'page_stop' });
    void this.outside.postStop().then(({ guardSilent }) => {
      if (guardSilent && this.view.stop) this.set({ guardSilent });
    });
  }

  private open() {
    this.drop();
    if (this.view.link !== 'first') this.set({ link: 'trying' });
    this.openedAt = this.heardAt = this.now();
    // Browsers hold a WebSocket back after others have failed, Firefox for up to a minute. HTTP is not held back: so a robot
    // that stays away is asked by HTTP, and a WebSocket is opened when it is there.
    if (this.tries < WAITS.length) {
      this.connect();
      return;
    }
    const { attempt } = this;
    void this.outside.answers().then((there) => {
      if (attempt !== this.attempt) return;
      if (there) this.connect();
      else this.lost();
    });
  }
  private connect() {
    const socket = this.outside.connect();
    this.socket = socket;
    socket.onopen = () => {
      if (this.socket !== socket) return;
      this.send({ t: 'hello', rate: 10 });
      this.send({ t: 'visible', visible: this.visible });
    };
    socket.onmessage = ({ data }) => {
      if (this.socket === socket && typeof data === 'string') this.read(JSON.parse(data) as LiveOut);
    };
    socket.onclose = () => {
      if (this.socket === socket) this.lost();
    };
  }
  /** Forgets the socket and everything that belonged to it. */
  private drop() {
    this.attempt++;
    const socket = this.socket;
    this.socket = null;
    if (socket) {
      socket.onopen = socket.onmessage = socket.onclose = null;
      socket.close();
    }
    for (const { done } of this.waiting.values()) done(VOID);
    this.waiting.clear();
    this.pings = [];
  }
  /** The socket stays: after a short gap everything that waited arrives on it, and this page still has control. */
  private silent() {
    this.panelBefore = this.view.panel;
    this.restFrom = 0;
    this.retryAt = this.heardAt + KEPT;
    this.noLink();
  }
  private lost() {
    this.drop();
    this.lease = '';
    this.restFrom = 0;
    this.retryAt = this.now() + (WAITS[Math.min(this.tries++, WAITS.length - 1)] ?? 0);
    this.noLink({ inControl: false, clearing: '', asked: null });
  }
  private noLink(more: Partial<View> = {}) {
    const stop = this.view.stop ? 'fail' : '';
    // what to do about a robot that may still move is told without a click
    const { state } = this.view;
    const panel = this.view.panel || (this.view.link === 'on' && state !== undefined && state.force !== 'limp');
    this.set({ link: 'lost', motion: null, stop, panel, ...more });
  }

  /** Every time the page runs. Time in which the browser did nothing is not counted as silence of the robot. */
  private awake() {
    const now = this.now();
    const slept = now - this.awakeAt - TICK;
    this.awakeAt = now;
    if (slept <= TICK) return;
    this.heardAt = Math.min(now, this.heardAt + slept);
    for (const ping of this.pings) if (!ping.took) ping.at = Math.min(now, ping.at + slept);
  }

  private tick() {
    this.awake();
    const now = this.now();
    for (const [id, { done, until }] of this.waiting)
      if (now > until) {
        this.waiting.delete(id);
        done(VOID);
      }
    if (this.view.stop) {
      const waited = now - this.stopAt;
      const stop =
        waited > NOT_CONFIRMED || this.view.link !== 'on' ? 'fail' : waited > STILL_SENDING ? 'wait' : 'sent';
      if (stop !== this.view.stop && this.view.stop !== 'fail') this.set({ stop });
      if (now - this.stopSentAt >= STILL_SENDING) this.sendStop();
    }
    if (this.view.link === 'lost') {
      if (now >= this.retryAt) this.retry();
      return;
    }
    if (this.view.link !== 'on') {
      if (now - this.openedAt > 4000) this.lost();
      return;
    }
    if (now - this.heardAt > TOO_SLOW) {
      if ((this.breaks.at(-1) ?? -Infinity) < this.heardAt) this.breaks.push(now);
      this.pause();
    }
    if (now - this.heardAt > SILENCE) {
      this.silent();
      return;
    }
    this.measure(now);
    if (!this.lease || this.view.stop) return;
    if (this.view.motion || this.restFrom) this.sendWish();
    else if (now - this.keepAt >= 2 * TICK - 5) {
      this.keepAt = now;
      this.send({ t: 'keep', lease: this.lease, seen: this.seen() }, this.pingId(now));
    }
  }

  /** The number for a message whose answer measures the delay: twice a second. */
  private pingId(now: number): number | undefined {
    if (now - this.pingAt < 490) return undefined;
    this.pingAt = now;
    const id = ++this.lastId;
    this.pings.push({ id, at: now, took: 0 });
    return id;
  }
  private measure(now: number) {
    if (!this.lease || this.view.stop) {
      const id = this.pingId(now);
      if (id !== undefined) this.send({ t: 'visible', visible: this.visible }, id);
    }
    this.pings = this.pings.filter((p) => now - p.at < 5000);
    this.breaks = this.breaks.filter((at) => now - at < BREAKS);
    // The middle one: a Wi-Fi sends a message again now and then, and that single one says nothing about the others.
    const took = this.pings.map((p) => p.took || now - p.at).filter((t, i) => this.pings[i]?.took || t > TOO_SLOW);
    const delay = Math.round(took.sort((x, y) => x - y)[took.length >> 1] ?? 0);
    const weak = (took.length >= 5 && delay > TOO_SLOW) || this.breaks.length > 1;
    // Not normal: every change. Normal: only a coarse one, so that nothing is drawn anew for a millisecond.
    if (weak !== this.view.weak || Math.abs(delay - this.view.delay) >= 10) this.set({ delay, weak });
    if (weak && delay > TOO_SLOW) this.pause();
  }

  private sendWish() {
    const now = this.now();
    const motion = this.view.motion;
    let wish: Wish = {};
    if (motion) {
      const next = motion.next();
      if (!next) {
        this.endMotion(true);
        return;
      }
      wish = next;
    }
    // Only the newest wish ever waits: nothing piles up behind a slow connection.
    // 1000 is enough: Firefox can keep counting bytes that have long arrived, but always less than one message (500).
    if (this.socket && this.socket.bufferedAmount > 1000) return;
    this.send({ t: 'wish', lease: this.lease, seen: this.seen(), ...wish }, this.pingId(now));
  }

  private read(message: LiveOut) {
    this.awake();
    this.heardAt = this.contactAt = this.now();
    if (this.view.link === 'lost') this.set({ link: 'on', panel: this.panelBefore || this.view.stop !== '' });
    switch (message.t) {
      case 'hello': {
        const back = this.everConnected;
        this.everConnected = true;
        this.tries = 0;
        this.set({ link: 'on', full: '', hello: message, state: undefined, guardSilent: false, delay: 0, weak: false });
        if (this.view.stop) {
          this.stopAt = this.now();
          this.stopNow = 0; // the clock of a computer that was restarted begins anew
          this.set({ stop: 'sent' });
          this.sendStop();
        }
        if (back) {
          if (!this.view.stop) this.set({ panel: false });
          this.note('Reconnected');
          this.outside.onBack?.();
        }
        break;
      }
      case 'state':
        this.readState(message);
        break;
      case 'event':
        if (message.what === 'asked' && message.client !== undefined)
          this.set({ asked: { client: message.client, reason: message.reason ?? '' } });
        if (message.what === 'ask_ended') this.set({ asked: null });
        if (
          message.what === 'control_ended' &&
          message.client === this.view.hello?.client &&
          message.now > this.leaseNow
        )
          this.loseControl();
        this.outside.onEvent?.(message);
        break;
      case 'result':
        this.readResult(message);
        break;
      case 'round':
        break;
    }
  }

  private readState(state: State) {
    const { state: before, hello } = this.view;
    if (state.status === 'settling' && before?.status !== 'settling') this.settlingFrom = state.round;
    const latched = state.last_stop && state.last_stop.round >= this.settlingFrom - 3;
    const stopping = state.status === 'settling' && latched === true;
    const change: Partial<View> = { state, stopping, doing: '' };
    if (state.status === 'moving') {
      const same = JSON.stringify(state.wish?.joints) === JSON.stringify(before?.wish?.joints);
      const now = this.view.motion?.doing ?? walkingWords(state.wish?.velocity ?? []);
      change.doing = now || (same ? this.view.doing : '');
    }
    // Confirmed by the robot's own state, never by the request alone.
    if (this.view.stop && !this.clears && state.now > this.stopNow && (state.status === 'stopped' || stopping)) {
      change.stop = '';
      change.guardSilent = false;
    }
    if (stopping || state.status === 'stopped') {
      if (before && !this.view.stopping && before.status !== 'stopped') change.note = null; // "Stop cleared" is over
      // the robot's own reason needs somebody to do something
      if (state.status === 'stopped' && before?.status !== 'stopped' && state.last_stop?.by.kind === 'guard')
        change.panel = true;
    } else if (before?.status === 'stopped') change.panel = false; // what it told is over
    this.set(change);
    if (before?.status === 'moving' && !stopping && ['settling', 'watching'].includes(state.status)) this.pause();
    if (this.restFrom && this.now() - this.restFrom > (state.status === 'moving' ? REST : 200)) this.restFrom = 0;
    if (this.lease && state.now > this.leaseNow && state.holder?.client !== hello?.client) this.loseControl();
    this.outside.onState?.(state);
  }

  private readResult(result: Result) {
    const ping = this.pings.find((p) => p.id === result.id);
    if (ping) ping.took = Math.max(1, this.now() - ping.at);
    const waiting = result.id === undefined ? undefined : this.waiting.get(result.id);
    if (waiting && result.id !== undefined) {
      this.waiting.delete(result.id);
      waiting.done(result);
      return;
    }
    if (result.ok) return;
    if (result.error === 'not_signed_in') {
      this.end();
      this.outside.signedOut();
      return;
    }
    // before its first word: the robot has no room for another window, and says so
    if (result.error === 'busy' && this.view.link !== 'on') {
      this.set({ full: result.message ?? '' });
      return;
    }
    if (result.error === 'guard_silent') {
      this.set({ guardSilent: true });
      return;
    }
    if (result.error === 'no_lease') {
      this.loseControl();
      return;
    }
    const { motion } = this.view;
    if (motion) {
      if (result.error === 'not_armed' && this.armFor(motion)) return; // its wish goes on, and counts from then on
      const doing = this.view.state;
      if (result.error === 'busy' && (doing?.status === 'settling' || (doing?.status === 'moving' && !doing.playing)))
        return; // the last step ends first
      if (result.error === 'too_old') {
        this.pause();
        return;
      }
      this.endMotion(false);
      this.refused(result);
    }
  }
}
