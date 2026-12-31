// A Live that talks to a fake robot without a network, on a clock that the test turns.
import { vi } from 'vitest';
import { type Client, FakeRobot } from '../fake/robot.ts';
import type { LiveIn } from '../src/contract/live.in.ts';
import { Live, type Outside, type Socket } from '../src/robot/live.ts';

export const ROSPIDER = new URL('../../robots/rospider/', import.meta.url);
export const SMALL = new URL('../../tests/robots/small/', import.meta.url);

export class Line {
  readonly robot: FakeRobot;
  readonly live: Live;
  /** everything the page sent, in order */
  sent: LiveIn[] = [];
  posted = 0;
  lostWhileMoving = 0;
  signedOut = 0;
  /** messages from the page vanish */
  deaf = false;
  /** milliseconds each way */
  delay = 0;
  /** the page hears nothing before this time, and then all of it in order */
  heldUntil = 0;
  private upUntil = 0;
  private asleep = 0;
  private socket: (Socket & { client?: Client }) | null = null;
  private ids = 0;
  private readonly timer: ReturnType<typeof setInterval>;

  constructor(folder = ROSPIDER, outside: Partial<Outside> = {}) {
    this.robot = new FakeRobot(folder);
    this.timer = setInterval(() => this.robot.tick(), this.robot.dt * 1000);
    this.live = new Live({
      connect: () => this.connect(),
      answers: () => Promise.resolve(!this.deaf),
      postStop: () => {
        this.posted += 1;
        return Promise.resolve({ guardSilent: false });
      },
      signedOut: () => (this.signedOut += 1),
      sentence: (result) => `refused: ${result.error}`,
      onLostWhileMoving: () => (this.lostWhileMoving += 1),
      now: () => Date.now(),
      ...outside,
    });
    this.live.start();
  }
  end() {
    this.live.end();
    clearInterval(this.timer);
  }
  cut() {
    const { socket } = this;
    this.socket = null;
    if (socket?.client) this.robot.leave(socket.client);
    socket?.onclose?.();
  }
  /** Nothing passes for a time, either way, and then all of it at once: a Wi-Fi that had to send again. */
  gap(milliseconds: number) {
    this.heldUntil = this.upUntil = Date.now() + milliseconds;
  }
  /** The browser does nothing for a time. When it goes on, its timers may come before the messages that wait. */
  stall(milliseconds: number) {
    this.heldUntil = Date.now() + milliseconds + 1;
    this.asleep = Date.now() + milliseconds;
    const { live } = this as unknown as { live: { tick: () => void } };
    const tick = live.tick.bind(live);
    live.tick = () => {
      if (Date.now() < this.asleep) return;
      live.tick = tick;
      tick();
    };
  }
  private connect(): Socket {
    const send = (message: unknown) => {
      const text = JSON.stringify(message);
      setTimeout(() => socket.onmessage?.({ data: text }), Math.max(this.delay, this.heldUntil - Date.now()));
    };
    let states: ReturnType<typeof setInterval> | undefined;
    const client: Client = {
      id: ++this.ids,
      kind: 'page',
      name: 'Desk',
      visible: true,
      tell: (event) => !this.deaf && send(event),
    };
    const socket: Socket & { client?: Client } = {
      readyState: 0, bufferedAmount: 0, onopen: null, onmessage: null, onclose: null, client,
      close: () => {
        clearInterval(states);
        this.robot.leave(client);
      },
      send: (text) => {
        const message = JSON.parse(text) as LiveIn;
        this.sent.push(message);
        if (this.deaf) return;
        setTimeout(() => {
          const { robot } = this;
          if (message.t === 'hello') {
            robot.clients.set(client.id, client);
            send({ t: 'hello', v: 1, now: robot.now, boot: robot.boot, round: robot.round, round_seconds: robot.dt, release: '1', robot: 'r', client: client.id, joints: [], offsets: [], kind: 'page', name: 'Desk', interface: '1.0' });
            states = setInterval(() => !this.deaf && send(robot.state()), 100);
          } else send(robot.answer(client, message));
        }, Math.max(this.delay, this.upUntil - Date.now()));
      },
    }; // prettier-ignore
    this.socket = socket;
    setTimeout(() => {
      socket.readyState = 1;
      socket.onopen?.();
    }, 1);
    return socket;
  }
}
/** Time goes on, with everything that is due in it. */
export const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms);
