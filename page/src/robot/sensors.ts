// Pictures and scans: asked for one at a time on a connection of their own, so that they never delay state or Stop.
import type { RobotInfo } from '../contract/http.ts';
import type { SensorIn } from '../contract/sensors.in.ts';
import type { Part, SensorItem, SensorOut } from '../contract/sensors.out.ts';
import { outward, place, type Place, type Shape, type Vec } from './shape.ts';

export interface Item {
  head: SensorItem;
  parts: Map<string, { part: Part; bytes: ArrayBuffer }>;
}
export interface Reading {
  item?: Item;
  /** seconds since the item was taken; undefined when there is none */
  age?: number;
  /** items a second, counted over the last 5 s */
  rate: number;
  /** code of the last refusal, while nothing arrives */
  error?: string;
}
type Want = SensorIn['want'];
interface Watcher {
  /** shortest time between two items, milliseconds */
  every: number;
  tell: () => void;
}
/**
 * Milliseconds without an answer after which the connection counts as dead. The robot answers within one second, if only
 * to say that it has nothing. After a gap in the Wi-Fi an old connection can stay silent for minutes where a new one works.
 */
const SILENT = 3000;
const AGAIN = 1000;
/** Seconds after which a sensor that gives nothing is silent, and not only starting. */
export const SILENT_AFTER = 2;

/** What a sensor is refused with that should send and does not. */
const NOTHING = ['no_data', 'sensor_missing'];

const url = (name: string) => `${location.origin.replace(/^http/, 'ws')}/api/v1/sensors/${name}`;

let held = false;
/** While the robot is away no sensor is asked for: each try that fails makes the browser hold back the next connections. */
export const hold = (away: boolean) => void (held = away);

/**
 * One sensor in one form. It keeps itself going while the page is visible and somebody watches, or the sensor is silent: a
 * fault that nobody looks at any more is neither forgotten nor kept when it is over.
 */
class Feed {
  private readonly name: string;
  private readonly want: Want;
  private readonly watchers = new Set<Watcher>();
  private socket: WebSocket | undefined;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private guard: ReturnType<typeof setInterval> | undefined;
  private item: Item | undefined;
  private arrivedAt = 0;
  private times: number[] = [];
  private error: string | undefined;
  /** when the robot said for the first and for the last time that it has nothing, since the last item */
  private refused: [number, number] | undefined;
  private coming: { head: SensorItem; parts: Item['parts'] } | undefined;
  private lenses = new Map<string, Part['lens']>();
  private askedAt = 0;
  private openAt = 0;
  private heardAt = 0;
  private waiting = false;

  constructor(name: string, want: Want) {
    this.name = name;
    this.want = want;
    document.addEventListener('visibilitychange', () => this.check());
  }

  watch(watcher: Watcher) {
    this.watchers.add(watcher);
    this.check();
    return () => {
      this.watchers.delete(watcher);
      this.check();
    };
  }
  reading(): Reading {
    const now = performance.now();
    // over the time between the first and the last of them: from the start it is the rate, and no count that climbs
    const times = this.times.filter((t) => now - t < 5000);
    const rate = times.length > 1 ? (1000 * (times.length - 1)) / ((times.at(-1) ?? 0) - (times[0] ?? 0)) : 0;
    if (!this.item) return { rate, error: this.error };
    const { head } = this.item;
    const age = Math.max(0, head.now - head.taken) + (now - this.arrivedAt) / 1000;
    return { item: this.item, age, rate, error: this.error };
  }
  /**
   * For how many seconds the robot has been saying that this sensor gives nothing. Silence of the connection, or a page
   * that the browser holds back, says nothing about the sensor.
   */
  lacking(): number {
    return this.refused ? (this.refused[1] - this.refused[0]) / 1000 : 0;
  }
  private isSilent = () => this.lacking() > SILENT_AFTER;

  /** Opens, opens anew or closes the connection, as things are now. */
  check() {
    if (this.watchers.size === 0 && !this.isSilent()) {
      clearInterval(this.guard);
      this.guard = undefined;
      this.rest();
      return;
    }
    this.guard ??= setInterval(() => this.check(), 500);
    const now = performance.now();
    if (document.hidden) {
      if (this.socket) this.rest();
    } else if (!this.socket) {
      if (now >= this.openAt) this.open();
    } else if (this.waiting && now - this.heardAt > SILENT) {
      this.drop();
      this.open();
    }
  }
  private open() {
    if (held) return;
    const socket = new WebSocket(url(this.name));
    socket.binaryType = 'arraybuffer';
    this.socket = socket;
    this.waiting = true;
    this.heardAt = performance.now();
    this.lenses.clear();
    socket.onopen = () => {
      this.waiting = false;
      this.ask();
    };
    socket.onmessage = ({ data }: MessageEvent<string | ArrayBuffer>) => this.read(data);
    socket.onclose = () => {
      if (this.socket !== socket) return;
      this.drop();
      this.openAt = performance.now() + AGAIN;
    };
  }
  private drop() {
    clearTimeout(this.timer);
    const { socket } = this;
    this.socket = undefined;
    this.coming = undefined;
    if (!socket) return;
    socket.onopen = socket.onmessage = socket.onclose = null;
    socket.close();
  }
  /** Nobody looks: nothing is asked for, and what was seen last is not shown later as if it were new. */
  private rest() {
    this.drop();
    this.openAt = 0;
    this.item = undefined;
    if (!this.isSilent()) {
      this.error = undefined;
      this.refused = undefined;
    }
    this.times = [];
  }
  private ask() {
    clearTimeout(this.timer);
    if (this.socket?.readyState !== WebSocket.OPEN || this.waiting) return;
    this.askedAt = this.heardAt = performance.now();
    this.waiting = true;
    const after = this.item && { after: this.item.head.number };
    this.socket.send(JSON.stringify({ want: this.want, ...after, wait_ms: 1000 } satisfies SensorIn));
  }
  private next(milliseconds: number) {
    this.waiting = false;
    this.timer = setTimeout(() => this.ask(), milliseconds);
  }
  private read(data: string | ArrayBuffer) {
    const now = (this.heardAt = performance.now());
    if (typeof data === 'string') {
      const head = JSON.parse(data) as SensorOut;
      if ('error' in head) {
        this.error = head.error;
        // one that is switched off in the settings has no fault
        this.refused = NOTHING.includes(head.error) ? [this.refused?.[0] ?? now, now] : undefined;
        // a sensor that is missing or switched off is asked again now and then, not all the time
        this.next(head.error === 'no_data' ? 100 : AGAIN);
        this.tell();
      } else this.coming = { head, parts: new Map() };
      return;
    }
    if (!this.coming) return;
    const { head, parts } = this.coming;
    const part = head.parts[parts.size];
    if (!part) return;
    // only the first answer on a connection carries the lens
    if (part.lens) this.lenses.set(part.kind, part.lens);
    parts.set(part.kind, { part: { ...part, lens: this.lenses.get(part.kind) }, bytes: data });
    if (parts.size < head.parts.length) return;
    this.coming = undefined;
    this.item = { head, parts };
    this.error = undefined;
    this.refused = undefined;
    if (this.watchers.size === 0) {
      this.check();
      return;
    }
    this.arrivedAt = now;
    this.times = [...this.times.filter((t) => now - t < 5000), now];
    const every = Math.min(...[...this.watchers].map((w) => w.every));
    this.next(Math.max(0, this.askedAt + every - now));
    this.tell();
  }
  private tell() {
    for (const { tell } of this.watchers) tell();
  }
}

const feeds = new Map<string, Feed>();
export function feed(name: string, want: Want): Feed {
  const key = `${name} ${JSON.stringify(want)}`;
  let found = feeds.get(key);
  if (!found) feeds.set(key, (found = new Feed(name, want)));
  return found;
}
export const SCAN: Want = { scan: 'raw' };
export const COLOR: Want = { color: 'jpeg' };
/** The robot has been saying for a while that this sensor gives nothing. A camera takes longer to start. */
export const isSilent = ({ name, kinds }: RobotInfo['sensors'][number]) =>
  kinds.includes('scan')
    ? feed(name, SCAN).lacking() > SILENT_AFTER
    : kinds.includes('color') && feed(name, COLOR).lacking() > 10;

// ---------------------------------------------------------------- what is in the bytes

export interface Scan {
  /** direction in radians, counterclockwise from ahead, and distance in meters; directions without a value are left out */
  points: [number, number][];
}
export function readScan(item: Item): Scan {
  const found = item.parts.get('scan');
  if (!found) return { points: [] };
  const { count = 0, first_angle = 0, step = 0 } = found.part;
  const distances = new DataView(found.bytes);
  const points: [number, number][] = [];
  for (let i = 0; i < Math.min(count, found.bytes.byteLength / 4); i++) {
    const d = distances.getFloat32(i * 4, true);
    if (d > 0 && Number.isFinite(d)) points.push([first_angle + i * step, d]);
  }
  return { points };
}
/** This near to the lidar, or to the middle line of a part of the robot, is the robot itself. */
const SELF = 0.085; // meters
const minus = (a: Vec, b: Vec): Vec => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot = (a: Vec, b: Vec) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
function awayFrom([from, to]: [Vec, Vec], p: Vec): number {
  const line = minus(to, from);
  const start = minus(p, from);
  const part = Math.min(1, Math.max(0, dot(start, line) / Math.max(1e-12, dot(line, line))));
  const off = minus(start, [line[0] * part, line[1] * part, line[2] * part]);
  return Math.sqrt(dot(off, off));
}
/**
 * The nearest thing that is not the robot, whose parts stand where the angles of its joints put them.
 * `frame`: the link that the lidar is. The same rule as in hexodus/own_body.py; tests/own_body.json holds for both.
 */
export function nearest(
  scan: Scan,
  outline: RobotInfo['outline'],
  frame: string,
  shape: Shape | undefined,
  angles: Record<string, number>,
): [number, number] | undefined {
  const places = shape ? place(shape, angles) : new Map<string, Place>();
  const seat = places.get(frame);
  const parts = (shape?.joints ?? []).flatMap(({ parent, child }): [Vec, Vec][] => {
    const [from, to] = [places.get(parent), places.get(child)];
    return from && to && child !== frame ? [[from.at, to.at]] : [];
  });
  const own = ([a, d]: [number, number]) => {
    if (d < SELF) return true;
    if (!seat) return false;
    const p = outward(seat, [d * Math.cos(a), d * Math.sin(a), 0]);
    const [x, y] = p;
    const edges = outline.filter(([x1, y1], i) => {
      const [x2 = 0, y2 = 0] = outline.at(i - 1) ?? [];
      return y1 > y !== y2 > y && x < ((x2 - x1) * (y - y1)) / (y2 - y1) + x1;
    });
    const onBody = edges.length % 2 === 1; // seen from above
    return onBody || parts.some((part) => awayFrom(part, p) < SELF);
  };
  return scan.points
    .filter((p) => !own(p))
    .reduce<[number, number] | undefined>((best, p) => (!best || p[1] < best[1] ? p : best), undefined);
}
const AROUND = ['ahead', 'ahead left', 'left', 'behind left', 'behind', 'behind right', 'right', 'ahead right'];
export const direction = (angle: number) => AROUND[((Math.round(angle / (Math.PI / 4)) % 8) + 8) % 8] ?? '';

/** Meters at a place of the depth picture, x and y from 0 to 1; undefined where the camera has no value. */
export function depthAt(item: Item, x: number, y: number): number | undefined {
  const found = item.parts.get('depth');
  if (!found) return undefined;
  const { width = 0, height = 0 } = found.part;
  const at = Math.min(height - 1, Math.floor(y * height)) * width + Math.min(width - 1, Math.floor(x * width));
  if (at < 0 || at * 2 + 2 > found.bytes.byteLength) return undefined;
  return new DataView(found.bytes).getUint16(at * 2, true) / 1000 || undefined;
}

export interface Row {
  name: string;
  values: number[];
}
/** The newest record of a table, one line for each column. */
export function lastRow(item: Item, kind: string): Row[] {
  const found = item.parts.get(kind);
  const columns = found?.part.columns ?? [];
  if (!found?.part.rows) return [];
  const view = new DataView(found.bytes);
  const size = columns.reduce((sum, c) => sum + Number(c.type.slice(1)) * (c.count ?? 1), 0);
  let at = (found.part.rows - 1) * size;
  const read = {
    f4: (p: number) => view.getFloat32(p, true), f8: (p: number) => view.getFloat64(p, true),
    u1: (p: number) => view.getUint8(p), u2: (p: number) => view.getUint16(p, true), u4: (p: number) => view.getUint32(p, true),
    i1: (p: number) => view.getInt8(p), i2: (p: number) => view.getInt16(p, true), i4: (p: number) => view.getInt32(p, true),
  }; // prettier-ignore
  return columns.map((c) => {
    const bytes = Number(c.type.slice(1));
    const values = Array.from({ length: c.count ?? 1 }, (_, i) => read[c.type](at + i * bytes));
    at += bytes * (c.count ?? 1);
    return { name: c.name, values };
  });
}
