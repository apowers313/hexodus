// Serves a fake robot with the routes and WebSockets of the real one, and the built page beside them.
import { readFile } from 'node:fs/promises';
import { createServer, type IncomingMessage, type Server, type ServerResponse } from 'node:http';
import { createServer as createSecure } from 'node:https';
import type { AddressInfo } from 'node:net';
import { extname } from 'node:path';
import { type WebSocket, WebSocketServer } from 'ws';
import errors from '../../contracts/errors.json' with { type: 'json' };
import type {
  ApplicationKey,
  Calibration,
  CheckReport,
  ErrorDetail,
  LogLine,
  LogLines,
  MediaFile,
  Meters,
  RecordingState,
  ReplayState,
  SelfCheck,
  SettingsReport,
  SetReplay,
  SetupInfo,
  UpdateStatus,
  VideoState,
  WifiNetwork,
} from '../src/contract/http.ts';
import type { LiveIn } from '../src/contract/live.in.ts';
import type { SensorIn } from '../src/contract/sensors.in.ts';
import type { Part, SensorItem } from '../src/contract/sensors.out.ts';
import { chimes, readChime } from './chimes.ts';
import { Clock } from './clock.ts';
import { type Client, FakeRobot } from './robot.ts';
import { HEIGHT, LENS, WIDTH } from './room.ts';

export const PASSWORD = 'only-for-the-fake-robot';
const DIST = new URL('../dist/', import.meta.url);
const TYPES: Record<string, string> = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript',
  '.css': 'text/css',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.webmanifest': 'application/manifest+json',
};
/** The rules for the browser that the real robot sends: nothing from outside, nothing written into the page itself. */
const RULES = "default-src 'self'; img-src 'self' blob:; media-src 'self' blob:; frame-ancestors 'none'";

/** as src/rospider_os/web/access.py says it */
const SIGNED_OUT =
  "You are signed out, but the robot couldn't save that: its SD card may be full or damaged. After its next start, a copy " +
  "of this browser's cookie works again. Once the card works, change the password: that signs out every browser.";
const FAKE_KEY = 'example-key-7f3a-not-a-real-one';
class Wrong extends Error {
  readonly detail: ErrorDetail;
  constructor(code: string, message?: string, more: Partial<ErrorDetail> = {}) {
    super(code);
    this.detail = { code, message: message ?? textOf(code), ...more };
  }
}
const known = errors.errors as Record<string, { http: number; text: string }>;
const textOf = (code: string) => known[code]?.text ?? code;

export class FakeServer {
  readonly robot: FakeRobot;
  readonly http: Server;
  /** stands still until somebody turns it */
  readonly clock: Clock;
  port = 0;
  /** signed in without a password, as "This laptop" */
  open: boolean;
  /** milliseconds that every live message needs, each way */
  delay = 0;
  /** requests that are answered only after so many milliseconds, by their path */
  late: Record<string, number> = {};
  /** requests that the robot refuses, by their path */
  fails: Record<string, ErrorDetail> = {};
  /** nothing answers: no page, no message, open connections fall silent */
  dark = false;
  /** it takes the order to shut down, and does not do it */
  staysOn = false;
  /** no room for another window: what the robot says then */
  full = '';
  /** the web program answers, the safety program does not */
  guardSilent = false;
  password = PASSWORD;
  /** the robot has no password yet: which of its two setups this address serves, or that the hour is over */
  setup: 'code' | 'own_wifi' | 'closed' | undefined;
  code = 'k7m2-9xpw';
  wifiCode = 'k7m2-9xpw-hd4c';
  wifiPassword = 'only-for-the-fake-wifi';
  wifiList: WifiNetwork[] = [
    { name: 'Home', signal: -52, kind: 'password' },
    { name: 'School-Staff', signal: -64, kind: 'user_name' },
    { name: 'Cafe', signal: -71, kind: 'open' },
  ];
  /** the Wi-Fi the robot is in */
  wifi: string | undefined = 'home-wifi';
  /** those it joins by itself */
  wifiKnown: string[] = ['home-wifi', 'Workshop'];
  setUpTried: Partial<SetupInfo> = {};
  /** the card takes no more writes: who signs out is signed in again after a restart */
  cardFull = false;
  update: UpdateStatus = {
    t: 'status', ok: true, running: '0.4.1', good: '0.4.1', previous: '0.4.0', host: 1,
    newest: { version: '0.4.2', notes: 'Fixes video that pauses after some minutes. Walks more smoothly on carpet.', host: 1 },
  }; // prettier-ignore
  /** what its programs wrote, newest first; left out: what a robot writes at its start. And how often somebody asked */
  log: LogLine[] | undefined;
  logAsked = 0;
  /** the robot's system is older than this question */
  logFails = '';
  /** the robot reaches the page with the releases */
  /** what comes of looking for an update; empty: it works */
  lookFails: { error?: string; message?: string } = {};
  /** what a check of the system finds wrong, by the name of the item */
  wrong: Record<string, [text: string, fix: string]> = {};
  /** files of the page as another release has them */
  files: Record<string, string> = {};
  /** the files that browsers asked for */
  readonly asked = new Set<string>();
  selfCheck: SelfCheck = { running: false, doing: '', left: 0, takes: 835, notes: [], can_undo: false, servos: [] };
  stopsReceived = 0;
  metersAsked = 0;
  /** meters that a test sets otherwise */
  measured: Partial<Meters> = {};
  /** texts for the small display */
  displayed: string[] = [];
  calibrated: Calibration[] = [];
  batteryWarning = 10; // what counts from the next restart
  /** by situation; what is missing is the original. */
  chimes: Record<string, string> = {};
  keys: ApplicationKey[] = [
    { id: 'key0', name: 'Programs', created: '2026-12-29T12:00:00Z', used: '2026-12-31T12:00:00Z' },
  ];
  sounds = true;
  /** what the robot was asked to play */
  tried: string[] = [];

  /** pictures and videos that the robot keeps, newest first */
  media: MediaFile[] = [];
  video: { name: string; begun: number; longest: number } | undefined;
  videoEnded: VideoState['last'];
  /** the recording of everything that is being made */
  recording: { name: string; begun: number } | undefined;
  recordingEnded: RecordingState['last'];
  /** it is a recording that is played; the robot's `replay` holds its name */
  replay: ReplayState | undefined;
  /** what every request about pictures and videos is refused with */
  mediaFails: string | undefined;

  /** All servos for the check of them; those not named are not checked. */
  servos(found: Record<string, SelfCheck['servos'][number]['result']> = {}, text = ''): SelfCheck['servos'] {
    return this.robot.info.joints.map((j) => ({
      joint: j.name, title: j.title, ...(j.servo !== undefined && { servo: j.servo }), result: found[j.name] ?? 'not_checked',
      text: found[j.name] ? text : 'Not checked.', ...(found[j.name] === 'good' && { reached: { low: j.limits[0], high: j.limits[1] } }),
    })); // prettier-ignore
  }

  /** What a Jetson Nano tells while the camera is watched. */
  private meters(): Meters {
    const { robot } = this;
    const wave = Math.sin(robot.now / 9) / 10;
    const program = (load: number, memory: number, more = {}) => ({
      load,
      memory: memory * 1e6,
      runs: 4300,
      restarts: 0,
      ...more,
    });
    return {
      now: robot.now, up: 4320, load: 0.34 + wave, cores: [0.41 + wave, 0.3, 0.36, 0.22], clock: [1.224e9, 1.479e9], slowed: false,
      memory: [2.1e9, 4e9], temperature: 61 + 10 * wave, temperatures: { cpu: 61 + 10 * wave, gpu: 58, pllx: 57, mem: 59 }, slows_at: 96.5, off_at: 96.5,
      gpu: { load: 0.12 + wave, clock: [3.07e8, 6.14e8], asleep: false },
      input_voltage: 5.02 + wave / 5, input_power: 6.1, storage: [18e9, 29e9], written: 3.4e8, writing: 9.2e4,
      network: { wlan0: { received: 2.1e4, sent: 5.1e5, errors: 0, again: 0 } }, usb_again: 0,
      programs: {
        guard: program(0.06, 9), motion: program(0.11, 61), web: program(0.22, 118, { memory_limit: 4e8 }),
        camera: program(0.71, 240, { memory_limit: 6e8 }), lidar: program(0.08, 38),
      },
      battery_lowest: 10.9,
      sensors: { camera: { reconnects: 0 }, scan: { rate: 9.9, age: 0.1, reconnects: 1 }, imu: { rate: 113.6, age: 0.02, reconnects: 0 } },
      counters: { rounds_late: 0, longest_round_us: 33545, plans_missed: 2, readings_failed: 17, bad_checksums: 0 },
      lost: { rm_lower: 12, limb_yaw: 5 },
    }; // prettier-ignore
  }

  private readonly names = new Map<string, string>();
  private readonly sockets = new WebSocketServer({ noServer: true });
  readonly ends = new AbortController();
  private readonly sensing = new Set<WebSocket>();
  private readonly muted = new WeakSet<WebSocket>();
  private clients = 0;

  private readonly secure: boolean;

  /** `tls`: a certificate and its key, for https as on the robot */
  constructor(
    folder: URL,
    {
      open = false,
      tls,
      clock = new Clock(),
    }: { open?: boolean; tls?: { key: string; cert: string }; clock?: Clock } = {},
  ) {
    this.clock = clock;
    this.robot = new FakeRobot(folder);
    this.robot.date = clock.date;
    this.selfCheck.servos = this.servos();
    this.open = open;
    this.secure = tls !== undefined;
    const answer = (q: IncomingMessage, a: ServerResponse) => void this.request(q, a);
    this.http = tls ? createSecure(tls, answer) : createServer(answer);
    this.http.on('upgrade', (request, socket, head) => {
      if (this.dark) {
        socket.destroy();
        return;
      }
      this.sockets.handleUpgrade(request, socket, head, (ws) => {
        const { pathname: path, searchParams } = new URL(request.url ?? '/', 'http://x');
        this.count(ws, searchParams.get('line') ?? '');
        const who = this.who(request);
        if (who === undefined) {
          ws.send(JSON.stringify({ t: 'result', now: this.robot.now, ok: false, error: 'not_signed_in' }));
          ws.close();
          return;
        }
        if (path === '/api/v1/live') this.live(ws, who);
        else if (path.startsWith('/api/v1/sensors/')) this.sensor(ws, path.slice(16));
        else ws.close();
      });
    });
  }
  async listen(port: number, host = '127.0.0.1'): Promise<this> {
    await new Promise<void>((done, failed) => this.http.once('error', failed).listen(port, host, done));
    this.port = (this.http.address() as AddressInfo).port;
    const end = this.clock.every(this.robot.dt * 1000, () => {
      if (!this.guardSilent) this.robot.tick();
    });
    this.ends.signal.addEventListener('abort', end);
    return this;
  }
  async close() {
    this.ends.abort();
    for (const ws of this.sockets.clients) ws.terminate();
    this.http.closeAllConnections();
    await new Promise((done) => this.http.close(done));
  }
  get url() {
    return `${this.secure ? 'https' : 'http'}://127.0.0.1:${this.port}`;
  }
  /** The open WebSockets by the name the browser gave each, with the messages that went out and came in. */
  readonly lines = new Map<string, { sent: number; got: number }>();
  private count(ws: WebSocket, name: string) {
    const line = { sent: 0, got: 0 };
    this.lines.set(name, line);
    const send = ws.send.bind(ws) as (data: unknown) => void;
    ws.send = (data: unknown) => {
      line.sent += 1;
      send(data);
    };
    ws.on('message', () => (line.got += 1));
    ws.on('close', () => this.lines.delete(name));
  }
  /** Requests without a whole answer yet, and those of them that wait for the clock. */
  readonly busy = new Set<ServerResponse>();
  readonly waiting = new Set<ServerResponse>();
  /** Breaks every open connection. */
  cut() {
    for (const ws of this.sockets.clients) ws.terminate();
  }
  /** What a gap in the Wi-Fi does to pictures and scans: those connections stay open and fall silent; new ones work. */
  muteSensors() {
    for (const ws of this.sensing) this.muted.add(ws);
  }
  /** Another client of the robot that this process plays, such as a program, the assistant or a second computer. */
  join(kind: Client['kind'], name: string, tell: Client['tell'] = () => undefined): Client {
    const client = { id: ++this.clients, kind, name, visible: true, tell };
    this.robot.clients.set(client.id, client);
    return client;
  }

  private who(request: IncomingMessage): string | undefined {
    const cookie = /fake=(\w+)/.exec(request.headers.cookie ?? '')?.[1];
    return (cookie && this.names.get(cookie)) ?? (this.open ? 'This laptop' : undefined);
  }

  // ---------------------------------------------------------------- live

  private live(ws: WebSocket, name: string) {
    const send = (message: unknown) => {
      if (this.dark) return;
      const text = JSON.stringify(message);
      if (this.delay) this.clock.after(this.delay, () => ws.readyState === ws.OPEN && ws.send(text));
      else if (ws.readyState === ws.OPEN) ws.send(text);
    };
    const { robot } = this;
    if (this.full) {
      send({ t: 'result', now: robot.now, ok: false, error: 'busy', message: this.full });
      ws.close();
      return;
    }
    const client = this.join('page', name, send);
    let end: (() => void) | undefined;
    const read = (message: LiveIn) => {
      if (this.dark) return;
      if (message.t === 'stop') this.stopsReceived++;
      if (this.guardSilent) {
        send({
          t: 'result',
          now: robot.now,
          ok: false,
          ...(message.id !== undefined && { id: message.id }),
          error: 'guard_silent',
        });
        return;
      }
      if (message.t === 'hello') {
        const joints = robot.info.joints.map((j) => j.name);
        send({
          t: 'hello',
          now: robot.now,
          v: 1,
          boot: robot.boot,
          round: robot.round,
          round_seconds: robot.dt,
          release: robot.info.release,
          robot: robot.info.name,
          client: client.id,
          joints,
          offsets: joints.map(() => 0),
          kind: 'page',
          name,
          interface: '1.0',
        });
        send(robot.state());
        end ??= this.clock.every(
          1000 / Math.min(30, message.rate ?? 10),
          () => !this.guardSilent && send(robot.state()),
        );
        return;
      }
      send(robot.answer(client, message));
    };
    ws.on('message', (data: Buffer) => {
      const message = JSON.parse(data.toString()) as LiveIn;
      if (this.delay) this.clock.after(this.delay, () => read(message));
      else read(message);
    });
    ws.on('close', () => {
      end?.();
      robot.leave(client);
    });
  }

  // ---------------------------------------------------------------- sensors

  /** how many connections ask for pictures or scans */
  get sensorConnections() {
    return this.sensing.size;
  }
  private sensor(ws: WebSocket, name: string) {
    const { robot } = this;
    const sensor = robot.info.sensors.find((s) => s.name === name);
    let first = true;
    this.sensing.add(ws);
    ws.on('close', () => this.sensing.delete(ws));
    ws.on('message', (data: Buffer) => {
      const { want, after, wait_ms = 500 } = JSON.parse(data.toString()) as SensorIn;
      const until = this.clock.now + wait_ms;
      const answer = () => {
        if (this.dark || this.muted.has(ws) || ws.readyState !== ws.OPEN) return;
        const item = sensor && robot.item(sensor);
        if (!sensor || !item) {
          ws.send(JSON.stringify({ now: robot.now, error: 'sensor_missing', message: textOf('sensor_missing') }));
          return;
        }
        const number = Math.round(item.at * 1000);
        if (after !== undefined && number <= after) {
          if (this.clock.now < until) return void this.clock.after(10, answer);
          ws.send(JSON.stringify({ now: robot.now, error: 'no_data', message: textOf('no_data') }));
          return;
        }
        const bytes = [...item.parts].filter(([kind]) => kind in want);
        const parts = bytes.map(([kind, b]): Part => {
          if (kind === 'scan')
            return {
              kind,
              as: 'raw',
              bytes: b.length,
              count: b.length / 4,
              first_angle: 0,
              step: (2 * Math.PI) / (b.length / 4),
              seconds: 0.1,
            };
          return {
            kind,
            as: kind === 'color' ? 'jpeg' : 'raw',
            bytes: b.length,
            width: WIDTH,
            height: HEIGHT,
            ...(first && { lens: LENS }),
          };
        });
        first = false;
        ws.send(
          JSON.stringify({ number, now: robot.now, taken: item.at, frame: sensor.frame, parts } satisfies SensorItem),
        );
        for (const [, b] of bytes) ws.send(b);
      };
      answer();
    });
  }

  // ---------------------------------------------------------------- requests

  private async request(request: IncomingMessage, answer: ServerResponse) {
    if (this.dark) {
      request.socket.destroy();
      return;
    }
    const path = new URL(request.url ?? '/', 'http://x').pathname;
    this.busy.add(answer);
    answer.once('close', () => [this.busy, this.waiting].forEach((all) => all.delete(answer)));
    const late = this.late[path];
    if (late !== undefined) {
      this.waiting.add(answer);
      await new Promise<void>((done) => this.clock.after(late, done));
      this.waiting.delete(answer);
      if (answer.destroyed) return; // the browser no longer waits for it
    }
    const reply = (status: number, body?: unknown, type = 'application/json') => {
      answer.writeHead(status, {
        'Content-Type': type,
        'Content-Security-Policy': RULES,
        'X-Content-Type-Options': 'nosniff',
        'Cache-Control': path.startsWith('/api/') ? 'no-store' : 'no-cache',
      });
      answer.end(body === undefined || typeof body === 'string' || Buffer.isBuffer(body) ? body : JSON.stringify(body));
    };
    try {
      const fails = this.fails[path];
      if (fails) throw new Wrong(fails.code, fails.message);
      if (!path.startsWith('/api/')) {
        const file = extname(path) && !path.startsWith('/media/') ? path.slice(1) : 'index.html'; // as web/app.py does
        this.asked.add(file);
        let bytes: Buffer | string | undefined =
          this.files[file] ?? (await readFile(new URL(file, DIST)).catch(() => undefined));
        if (bytes && file === 'manifest.webmanifest') {
          const { name } = this.robot.info;
          bytes = JSON.stringify({ ...(JSON.parse(bytes.toString()) as object), name, short_name: name });
        }
        if (bytes) reply(200, bytes, TYPES[extname(file)] ?? 'application/octet-stream');
        else reply(404, '');
        return;
      }
      const file = /^\/api\/v1\/media\/((?:picture|video|recording)-[\w-]+\.\w+)(\/cover)?$/.exec(path);
      if (file && request.method === 'GET') {
        await this.mediaFile(file[1] ?? '', file[2] !== undefined, request, answer);
        return;
      }
      let text = '';
      for await (const chunk of request) text += String(chunk);
      const body = (text ? JSON.parse(text) : {}) as Record<string, unknown>;
      const result = this.route(`${request.method} ${path.slice(8)}`, body, request, answer);
      if (result === undefined) reply(204);
      else if (typeof result === 'string') reply(200, result, 'text/plain');
      else reply(200, result);
    } catch (error) {
      if (!(error instanceof Wrong)) throw error;
      reply(known[error.detail.code]?.http ?? 500, { error: error.detail });
    }
  }
  private async mediaFile(name: string, cover: boolean, request: IncomingMessage, answer: ServerResponse) {
    if (this.who(request) === undefined) throw new Wrong('not_signed_in');
    if (!this.media.some((f) => f.name === name)) throw new Wrong('not_found');
    const camera = this.robot.info.sensors.find((s) => s.kinds.includes('color'));
    const film = name.endsWith('.webm') && !cover;
    const bytes = name.endsWith('.mcap')
      ? Buffer.from('made up')
      : film
        ? await readFile(new URL('video.webm', import.meta.url))
        : ((camera && this.robot.item(camera)?.parts.get('color')) ?? Buffer.alloc(0));
    // a player asks for parts of a video
    const [, from, to] = /^bytes=(\d+)-(\d*)$/.exec(request.headers.range ?? '') ?? [];
    const [first, last] = [Number(from ?? 0), Math.min(Number(to || Infinity), bytes.length - 1)];
    answer.writeHead(from === undefined ? 200 : 206, {
      'Content-Type': name.endsWith('.mcap') ? 'application/octet-stream' : film ? 'video/webm' : 'image/jpeg',
      'Content-Length': last - first + 1,
      'Accept-Ranges': 'bytes',
      'Cache-Control': 'no-store',
      'Content-Security-Policy': RULES,
      ...(from !== undefined && { 'Content-Range': `bytes ${first}-${last}/${bytes.length}` }),
    });
    answer.end(bytes.subarray(first, last + 1));
  }
  keep(kind: MediaFile['kind'], more: Partial<MediaFile> = {}): MediaFile {
    const number = String(this.media.length + 1 + (this.video ? 1 : 0)).padStart(6, '0');
    const time = `${this.clock.date().toISOString().slice(0, 19)}Z`;
    const name = `${kind}-${number}-${time.replace(/[-:]/g, '')}.${{ video: 'webm', picture: 'jpg', recording: 'mcap' }[kind]}`;
    const file: MediaFile = { name, kind, bytes: kind === 'video' ? 11_300_000 : 41_000, time, ...more };
    this.media.unshift(file);
    return file;
  }
  private recorded(): RecordingState {
    const { recording } = this;
    const seconds = recording && (this.clock.now - recording.begun) / 1000;
    return {
      ...(recording &&
        seconds !== undefined && {
          recording: {
            name: recording.name, seconds, longest: 1800, bytes: Math.round(seconds * 1.5e6),
            pictures: Math.round(seconds * 14), missed: 0, waiting: false,
          },
        }),
      ...(this.recordingEnded && { last: this.recordingEnded }),
    }; // prettier-ignore
  }
  private filmed(): VideoState {
    const { video } = this;
    if (video && (this.clock.now - video.begun) / 1000 >= video.longest) this.endVideo('time');
    return {
      ...(this.video && {
        video: {
          name: this.video.name,
          seconds: (this.clock.now - this.video.begun) / 1000,
          longest: this.video.longest,
          waiting: false,
        },
      }),
      ...(this.videoEnded && { last: this.videoEnded }),
    };
  }
  endVideo(why: 'asked' | 'time' | 'no_space' | 'failed') {
    const { video } = this;
    if (!video) return;
    this.media = this.media.map((f) =>
      f.name === video.name ? { ...f, seconds: (this.clock.now - video.begun) / 1000 } : f,
    );
    this.videoEnded = { name: video.name, why };
    this.video = undefined;
  }
  private route(
    what: string,
    body: Record<string, unknown>,
    request: IncomingMessage,
    answer: ServerResponse,
  ): unknown {
    const { robot } = this;
    const who = this.who(request);
    if (what === 'GET session')
      return {
        name: robot.info.name,
        signed_in: who !== undefined && !this.setup,
        ...(this.setup && { setup: this.setup }),
        ...(who && !this.setup && { computer: who, assistant: false }),
      };
    if (this.setup && what !== 'POST login') return this.firstSetup(what, body, request, answer);
    if (what === 'POST login') {
      if (body.password !== this.password) throw new Wrong('not_signed_in', 'Wrong password.');
      const cookie = Math.random().toString(36).slice(2);
      this.names.set(cookie, String(body.name));
      answer.setHeader('Set-Cookie', `fake=${cookie}; Path=/; HttpOnly; SameSite=Strict`);
      return undefined;
    }
    if (who === undefined) throw new Wrong('not_signed_in');
    const cookie = /fake=(\w+)/.exec(request.headers.cookie ?? '')?.[1] ?? '';
    const locked = () => {
      if (robot.state().cannot.lock) throw new Wrong('motors_on');
    };
    const act = (job: () => void) => {
      locked();
      job();
      return { t: 'result', ok: true };
    };
    const [, method, id] = /^(DELETE|POST) application-keys\/(.+)$/.exec(what) ?? [];
    if (id) {
      const known = this.keys.find((key) => key.id === id);
      if (!known) throw new Wrong('not_found');
      if (method === 'POST') {
        this.keys = this.keys.map((key) =>
          key === known ? { ...key, created: this.clock.date().toISOString(), used: undefined } : key,
        );
        return { key: FAKE_KEY };
      }
      this.keys = this.keys.filter((key) => key !== known);
      return undefined;
    }
    if (this.mediaFails && /media|video|recording/.test(what)) throw new Wrong(this.mediaFails);
    if (what.startsWith('DELETE media/')) {
      this.media = this.media.filter((f) => f.name !== what.slice(13));
      return undefined;
    }
    switch (what) {
      case 'GET media':
        return { files: this.media, room: 9.4e9 };
      case 'POST media/picture':
        return this.keep('picture');
      case 'GET video':
        return this.filmed();
      case 'POST video': {
        if (this.video) throw new Wrong('busy', 'A video is being recorded already.');
        const { name } = this.keep('video');
        this.video = { name, begun: this.clock.now, longest: Number(body.seconds ?? 1800) };
        return this.filmed();
      }
      case 'POST video/end':
        this.endVideo('asked');
        return this.filmed();
      case 'GET recording':
        return this.recorded();
      case 'POST recording':
        if (this.recording) throw new Wrong('busy', 'Everything is being recorded already.');
        this.recording = { name: this.keep('recording', { bytes: 1_200_000_000 }).name, begun: this.clock.now };
        return this.recorded();
      case 'POST recording/end': {
        const { recording } = this;
        if (!recording) return this.recorded();
        const seconds = (this.clock.now - recording.begun) / 1000;
        this.media = this.media.map((f) => (f.name === recording.name ? { ...f, seconds } : f));
        this.recordingEnded = { name: recording.name, why: 'asked' };
        this.recording = undefined;
        return this.recorded();
      }
      case 'GET replay':
      case 'POST replay':
        if (!this.replay) throw new Wrong('not_found');
        this.replay = { ...this.replay, ...(body as SetReplay) };
        return this.replay;
      case 'POST logout':
        this.names.delete(cookie);
        this.open = false;
        if (this.cardFull) throw new Wrong('no_space', SIGNED_OUT);
        return undefined;
      case 'POST computer-name':
        this.names.set(cookie, String(body.name));
        return undefined;
      case 'POST password':
        if (body.current !== this.password) throw new Wrong('not_signed_in');
        this.password = String(body.new);
        return undefined;
      case 'GET application-keys':
        return { keys: this.keys };
      case 'POST application-keys':
        this.keys = [
          ...this.keys,
          { id: `key${++this.clients}`, name: String(body.name), created: this.clock.date().toISOString() },
        ];
        return { key: FAKE_KEY };
      case 'GET robot':
        return robot.info;
      case 'GET robot/urdf':
        return robot.urdf;
      case 'GET robot/model':
        if (!robot.drawn) throw new Wrong('not_found');
        return robot.drawn;
      case 'GET state':
        return robot.state();
      case 'GET stops':
        return { stops: robot.stopHistory };
      case 'GET computer':
        return {
          now: robot.now,
          title: 'Jetson Nano',
          up: 4320,
          clock_set: true,
          temperature: this.meters().temperature,
          load: this.meters().load,
          memory: [2.1e9, 4e9],
          storage: [18e9, 29e9],
          network: this.wifi
            ? { name: this.wifi, signal: -54, bars: 4, addresses: ['192.0.2.50'], can_join: true }
            : { addresses: ['192.0.2.50'], can_join: true },
        };
      case 'GET meters':
        this.metersAsked++;
        return { ...this.meters(), ...this.measured };
      case 'POST display':
        this.displayed.push(String(body['text']));
        return undefined;
      case 'POST stop':
        this.stopsReceived++;
        if (this.guardSilent) throw new Wrong('guard_silent');
        robot.latch({ kind: 'page', name: who }, 'page_stop');
        return undefined;
      case 'GET settings':
        return this.settings();
      case 'GET check':
        return this.check();
      case 'GET logs/lines':
        return this.logLines(new URL(request.url ?? '/', 'http://x').searchParams);
      case 'GET logs':
        return 'Log of a robot that is only a program.\n';
      case 'POST settings/battery-warning':
        this.batteryWarning = Number(body.percent);
        return;
      case 'POST settings/lie-down-after':
        robot.info = { ...robot.info, lie_down_after: Number(body.seconds) };
        return;
      case 'GET chimes':
        return chimes(this.chimes, this.sounds);
      case 'POST chimes':
        this.chimes = { ...this.chimes, [String(body.situation)]: String(body.chime) };
        return;
      case 'POST chimes/check':
        return readChime(String(body.chime), body.situation as string | undefined);
      case 'POST chimes/play':
        this.tried.push(String(body.chime));
        return;
      case 'GET self-check':
        return this.selfCheck;
      case 'POST self-check':
        if (this.robot.holder) throw new Wrong('held_by_other');
        this.selfCheck = {
          ...this.selfCheck, running: true, doing: 'Base turn', left: 820, ended: undefined, time: undefined,
          servos: this.servos({ limb_yaw: 'in_progress' }),
        }; // prettier-ignore
        return undefined;
      case 'POST self-check/end':
        this.selfCheck = { ...this.selfCheck, running: false, doing: '', left: 0, ended: 'You ended the check.' };
        return undefined;
      case 'POST self-check/undo':
        this.selfCheck = { ...this.selfCheck, can_undo: false, notes: ['What the robot had set by itself is undone.'] };
        return undefined;
      case 'POST calibration': {
        this.calibrate(body as unknown as Calibration);
        return;
      }
      case 'GET wifi':
        return {
          card: true,
          networks: this.wifiList,
          kept_when_opened: true,
          known: this.wifiKnown.map((name) => ({ name, in_use: name === this.wifi })),
        };
      case 'POST wifi/forget': {
        const name = String(body.network);
        if (!this.wifiKnown.includes(name)) throw new Wrong('not_found');
        const follows = this.wifiKnown.length === 1 ? 'wifi_last' : name === this.wifi ? 'wifi_in_use' : '';
        if (follows && body.confirmed !== follows) throw new Wrong(follows);
        this.wifiKnown = this.wifiKnown.filter((known) => known !== name);
        if (name === this.wifi) this.wifi = undefined;
        return undefined;
      }
      case 'POST wifi':
        locked();
        this.joinWifi(body.network, body.password);
        this.wifi = String(body.network);
        this.wifiKnown = [...new Set([...this.wifiKnown, this.wifi])];
        return undefined;
      case 'GET update':
        return this.update;
      case 'POST update/check': {
        // accepted at once; the outcome is told later, by the status
        const last = {
          action: 'check' as const,
          ok: !this.lookFails.error,
          ...this.lookFails,
        };
        this.update = { ...this.update, doing: 'check' };
        this.clock.after(1000, () => (this.update = { ...this.update, doing: undefined, last }));
        return { t: 'result', ok: true };
      }
      case 'POST update/install':
        return act(() => this.install(String(body.version), 'install'));
      case 'POST update/go-back':
        return act(() => this.install(this.update.previous ?? '', 'go_back'));
      case 'POST update/restart':
        return act(() => this.clock.after(300, () => this.restart()));
      case 'POST update/power-off':
        act(() => this.clock.after(500, () => (this.dark = !this.staysOn)));
        return { within: 90 };
      default:
        throw new Wrong('bad_message');
    }
  }
  private joinWifi(network: unknown, password: unknown) {
    if (!this.wifiList.some((n) => n.name === network)) throw new Wrong('wifi_not_found');
    if (password !== this.wifiPassword) throw new Wrong('wifi_wrong_password');
  }
  private firstSetup(
    what: string,
    body: Record<string, unknown>,
    request: IncomingMessage,
    answer: ServerResponse,
  ): unknown {
    const { robot } = this;
    if (what === 'GET setup' && this.setup === 'own_wifi')
      return {
        code: this.wifiCode,
        page: `http://${robot.info.name}.local`,
        networks: this.wifiList,
        network: '',
        password_kept: false,
        ...this.setUpTried,
      };
    if (what !== 'POST setup') throw new Wrong('not_signed_in');
    if (this.setup === 'closed') throw new Wrong('not_allowed', 'Setup is closed. Switch the robot off and on.');
    if (this.setup === 'code') {
      if (body.code !== this.code) throw new Wrong('not_signed_in', 'That is not the code on the display.');
      this.password = String(body.password);
      this.setup = undefined;
      return this.route('POST login', body, request, answer);
    }
    if (typeof body.password === 'string' && body.password) this.password = body.password;
    // as the real robot does: it answers, leaves, and comes back when it could not join
    this.clock.after(200, () => {
      this.dark = true;
      try {
        this.joinWifi(body.network, body.wifi_password);
        this.setup = undefined;
      } catch (error) {
        const failed =
          error instanceof Wrong && error.detail.code === 'wifi_not_found' ? 'not_found' : 'wrong_password';
        this.setUpTried = { failed, network: String(body.network), password_kept: true };
        this.clock.after(3000, () => (this.dark = false));
      }
    });
    return undefined;
  }
  private restart() {
    const { robot } = this;
    robot.mistakes = [];
    robot.status = 'watching';
    if (robot.info.battery)
      robot.info = { ...robot.info, battery: { ...robot.info.battery, warning: this.batteryWarning } };
    this.cut();
  }
  private install(version: string, action: 'install' | 'go_back') {
    const before = this.update.running;
    const steps = ['fetching', 'checking', 'starting', 'on_trial'] as const;
    steps.forEach((step, i) =>
      this.clock.after(i * 700, () => (this.update = { ...this.update, doing: action, step, trial: version })),
    );
    this.clock.after(2800, () => {
      this.update = {
        ...this.update,
        doing: undefined,
        step: undefined,
        trial: undefined,
        running: version,
        good: version,
        previous: before,
        last: { action, ok: true, version },
      };
      this.robot.info = { ...this.robot.info, release: version };
      this.cut();
    });
  }
  private calibrate(body: Calibration) {
    const { robot } = this;
    if (robot.status !== 'stopped') throw new Wrong('not_stopped');
    if (robot.state().force !== 'limp') throw new Wrong('motors_on');
    this.calibrated.push(body);
    return undefined;
  }
  private settings(): SettingsReport {
    const file = '/etc/rospider/robot.toml';
    return {
      mistakes: this.robot.mistakes,
      ignored: [],
      battery_warning: this.batteryWarning,
      values: [
        { path: 'robot', value: '"rospider"', origin: 'default', default: '"rospider"', text: 'Which robot this is.' },
        { path: 'power', value: '"lipo-3s"', origin: file, default: '"lipo-3s"', text: 'What feeds the servos.' },
        {
          path: 'speed.x',
          value: '0.12',
          origin: file,
          default: '0.15',
          unit: 'm/s',
          range: '0.01 to 0.15',
          text: 'Top speed ahead and back.',
        },
        {
          path: 'camera.rate',
          value: '10',
          origin: 'default',
          default: '10',
          unit: 'a second',
          range: '1 to 30',
          text: 'Pictures each second.',
        },
        ...this.robot.info.joints.map((joint) => ({
          path: `limits.joints.${joint.name}`,
          value: JSON.stringify(joint.limits),
          origin: 'default',
          unit: 'rad',
          text: 'The range in force.',
        })),
      ],
    };
  }
  private logLines(asks: URLSearchParams): LogLines {
    this.logAsked++;
    if (this.logFails) throw new Wrong('needs_host', this.logFails);
    const [count, before, part] = [Number(asks.get('lines') ?? 200), asks.get('before') ?? '~', asks.get('part')];
    this.log ??= this.started();
    const older = this.log.filter((l) => l.time < before && (!part || l.part === part));
    const lines = older.slice(0, count);
    return { lines, ...(older.length > count && { before: lines.at(-1)?.time }) };
  }
  /** What a robot wrote since its start, 40 s ago. */
  private started(): LogLine[] {
    const at = (ms: number) => `${new Date(this.clock.date().getTime() - 40_000 + ms).toISOString().slice(0, -1)}000Z`;
    const board = this.robot.status !== 'not_known';
    const unknown = ['supply', 'joints', 'tilt', 'battery'];
    const wrote: [LogLine['part'], string, LogLine['result']?][] = [
      ['system', 'The setup file was applied.'], ['system', 'Finished rospider-settings.service - Robot: check and join the settings.'],
      ['safety', board ? 'the control board answers' : 'the control board is silent; its port is opened again, once'],
      ['camera', 'rospider-camera 0.1.3: aurora930, waiting for readers'], ['lidar', 'lidar: /dev/rospider/lidar is open'],
      ['recorder', 'recorder: Recording goes on'], ['walking', 'motion: Connected to the guard'], ['website', 'Ready: /run/rospider/web/api.sock'],
      ['website', 'Connected to the guard'],
      ...this.check().items.map((i): [LogLine['part'], string, LogLine['result']] =>
        board || !unknown.concat('board').includes(i.name) ? ['system', `${i.title}: ${i.text}`, i.ok ? 'ok' : 'wrong']
        : i.name === 'board' ? ['system', 'Control board: Control board not responding. Turn on the robot\'s power and check the USB cable of the control board.', 'wrong']
        : ['system', `${i.title}: Unknown while the control board is not responding.`, 'not_checked']),
      ['wifi', 'The Wi-Fi was tried: joined.'], ['lidar', 'lidar: no whole turn for 2 s (packets: 1204 good, 3 damaged)'],
      ['website', 'Warning: A sign-in from 192.0.2.7 had a wrong password'],
    ]; // prettier-ignore
    return wrote.map(([part, text, result], i) => ({ time: at(i * 700), part, text, ...(result && { result }) })).reverse(); // prettier-ignore
  }
  private check(): CheckReport {
    const items: [string, string, string][] = [
      ['guard', 'Safety program', 'Responds.'], ['board', 'Control board', 'Responds.'], ['supply', 'Servo power', 'On.'],
      ['joints', 'Servos', `${this.robot.info.joints.length} of ${this.robot.info.joints.length}.`], ['tilt', 'IMU', 'Sends data.'], ['motion', 'Walking program', 'Runs.'],
      ...(this.robot.info.battery ? [['battery', 'Battery', `${this.robot.volts.toFixed(1)} V.`] as [string, string, string]] : []),
      ['settings', 'Settings', 'No errors.'], ['calibration', 'Calibration', 'None. The robot does not need one.'],
      ...this.robot.info.sensors.map((s): [string, string, string] => [`sensor_${s.name}`, s.title, '0.1 s old.']),
      ['storage', 'Memory card', '18.2 GB free.'], ['clock', 'Clock', 'Set.'], ['release', 'Release', '12 days old.'],
    ]; // prettier-ignore
    return {
      now: this.robot.now,
      time: this.clock.date().toISOString(),
      items: items.map(([name, title, text]) => {
        const mistake = name === 'settings' && this.robot.mistakes[0];
        const wrong = mistake
          ? [`Line ${mistake.line}.`, 'Settings file error. Fix it to move the robot.']
          : this.wrong[name];
        return { name, title, ok: !wrong, text: wrong?.[0] ?? text, ...(wrong?.[1] && { fix: wrong[1] }) };
      }),
    };
  }
}
