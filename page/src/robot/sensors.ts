// Pictures and scans: asked for one at a time on a connection of their own, so that they never delay state or Stop.
import type { RobotInfo } from '../contract/http.ts';
import type { SensorIn } from '../contract/sensors.in.ts';
import type { Part, SensorItem, SensorOut } from '../contract/sensors.out.ts';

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
  want: Want;
  /** shortest time between two items, milliseconds */
  every: number;
  tell: () => void;
}

const url = (name: string) => `${location.origin.replace(/^http/, 'ws')}/api/v1/sensors/${name}`;

class Feed {
  private readonly name: string;
  private readonly watchers = new Set<Watcher>();
  private socket: WebSocket | undefined;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private item: Item | undefined;
  private arrivedAt = 0;
  private times: number[] = [];
  private error: string | undefined;
  private coming: { head: SensorItem; parts: Item['parts'] } | undefined;
  private lenses = new Map<string, Part['lens']>();
  private askedAt = 0;
  private watchedFrom = 0;
  private answered = true;

  constructor(name: string) {
    this.name = name;
  }

  watch(watcher: Watcher) {
    this.watchers.add(watcher);
    if (this.watchers.size === 1) {
      this.watchedFrom = performance.now();
      this.open();
    }
    return () => {
      this.watchers.delete(watcher);
      if (this.watchers.size === 0) this.close();
    };
  }
  reading(): Reading {
    const now = performance.now();
    const rate = this.times.filter((t) => now - t < 5000).length / 5;
    if (!this.item) return { rate, error: this.error };
    const { head } = this.item;
    const age = Math.max(0, head.now - head.taken) + (now - this.arrivedAt) / 1000;
    return { item: this.item, age, rate, error: this.error };
  }

  /** Seconds without an item while somebody watches; undefined while nobody does. */
  silentFor(): number | undefined {
    if (this.watchers.size === 0) return undefined;
    return this.reading().age ?? (performance.now() - this.watchedFrom) / 1000;
  }
  /** Opens a new connection, for a picture that has stalled. */
  again() {
    if (this.watchers.size === 0) return;
    clearTimeout(this.timer);
    const socket = this.socket;
    this.socket = undefined;
    socket?.close();
    this.coming = undefined;
    this.open();
  }

  private open() {
    const socket = new WebSocket(url(this.name));
    socket.binaryType = 'arraybuffer';
    this.socket = socket;
    this.answered = true;
    this.lenses.clear();
    socket.onopen = () => this.ask();
    socket.onmessage = ({ data }: MessageEvent<string | ArrayBuffer>) => this.read(data);
    socket.onclose = () => {
      if (this.socket === socket) this.timer = setTimeout(() => this.open(), 1000);
    };
  }
  private close() {
    clearTimeout(this.timer);
    const socket = this.socket;
    this.socket = undefined;
    socket?.close();
    this.coming = undefined;
    this.item = undefined;
    this.times = [];
  }
  private ask() {
    clearTimeout(this.timer);
    if (this.socket?.readyState !== WebSocket.OPEN || !this.answered || this.watchers.size === 0) return;
    this.askedAt = performance.now();
    this.answered = false;
    const want: Want = Object.fromEntries([...this.watchers].flatMap((w) => Object.entries(w.want)));
    const after = this.item && { after: this.item.head.number };
    this.socket.send(JSON.stringify({ want, ...after, wait_ms: 1000 } satisfies SensorIn));
  }
  private next() {
    this.answered = true;
    const every = Math.min(...[...this.watchers].map((w) => w.every));
    this.timer = setTimeout(() => this.ask(), Math.max(0, this.askedAt + every - performance.now()));
  }
  private read(data: string | ArrayBuffer) {
    if (typeof data === 'string') {
      const head = JSON.parse(data) as SensorOut;
      if ('error' in head) {
        this.error = head.error;
        // a sensor that is missing or switched off is asked again now and then, not all the time
        this.answered = true;
        this.timer = setTimeout(() => this.ask(), head.error === 'no_data' ? 100 : 2000);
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
    this.arrivedAt = performance.now();
    this.times = [...this.times.filter((t) => this.arrivedAt - t < 5000), this.arrivedAt];
    this.next();
    this.tell();
  }
  private tell() {
    for (const { tell } of this.watchers) tell();
  }
}

const feeds = new Map<string, Feed>();
export function feed(name: string): Feed {
  let found = feeds.get(name);
  if (!found) feeds.set(name, (found = new Feed(name)));
  return found;
}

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
/** Along a drawn leg and around the lidar, this near is the robot itself. */
const SELF = 0.05; // meters
const LEG = 0.137; // meters from hip to foot in the pose of standing
/** The nearest thing that is not the robot. `seat`: where on the robot the lidar stands, ahead and left. */
export function nearest(
  scan: Scan,
  { outline, legs }: Pick<RobotInfo, 'outline' | 'legs'>,
  [ahead = 0, left = 0]: readonly number[] = [],
): [number, number] | undefined {
  // ponytail: legs as straight lines outward and slightly along; from the measured angles if a swung leg shows up
  const own = ([a, d]: [number, number]) => {
    const [x, y] = [ahead + d * Math.cos(a), left + d * Math.sin(a)];
    let inside = d < SELF;
    outline.forEach(([x1, y1], i) => {
      const [x2 = 0, y2 = 0] = outline.at(i - 1) ?? [];
      if (y1 > y !== y2 > y && x < ((x2 - x1) * (y - y1)) / (y2 - y1) + x1) inside = !inside;
    });
    return (
      inside ||
      legs.some(({ hip_at: [hx, hy] }) => {
        const out = Math.atan2(hy, hx / 2);
        const along = Math.min(LEG, Math.max(0, (x - hx) * Math.cos(out) + (y - hy) * Math.sin(out)));
        return Math.hypot(x - hx - along * Math.cos(out), y - hy - along * Math.sin(out)) < SELF;
      })
    );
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
