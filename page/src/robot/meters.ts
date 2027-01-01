// The meters of the robot's computer: four for everybody, and the rows of the tables that help to find a fault.
import type { Meters, RobotInfo } from '../contract/http.ts';
import { count, readable } from './words.ts';

export interface Meter {
  key: 'load' | 'memory' | 'gpu' | 'temperature';
  name: string;
  /** a temperature stands in it as "61 C" */
  value: string;
  /** of its bar and its line: 0 to 1, or degrees Celsius */
  track: number;
  /** of a temperature: where the computer slows down, and where it switches off */
  limits?: [number | undefined, number];
  /** why somebody should look at it */
  odd?: string;
  facts: [string, string][];
  what?: string;
}

const percent = (share: number) => `${Math.round(share * 100)}%`;
const mega = (hertz: number) => Math.round(hertz / 1e6);
export function bytes(n: number): string {
  const [size, unit] = n >= 1e9 ? [1e9, 'GB'] : n >= 1e6 ? [1e6, 'MB'] : [1e3, 'kB'];
  return `${(n / size).toFixed(n / size < 10 && n > 0 ? 1 : 0)} ${unit}`;
}
export function lasting(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  if (minutes < 1) return `${Math.floor(seconds)} s`;
  if (minutes < 60) return `${minutes} min`;
  return minutes < 1440 ? `${Math.floor(minutes / 60)} h ${minutes % 60} min` : count(Math.floor(minutes / 1440), 'day', 'days');
} // prettier-ignore

const HOT = 10; // degrees below the point where the computer helps itself
const FULL = 0.9; // of the memory
const RECORDS = 2e9; // bytes free on the card: with less nothing is recorded
const OFF = 102; // degrees, for a computer that does not say where it switches off

const ZONES: Record<string, string> = { cpu: 'CPU', gpu: 'GPU', pllx: 'PLL', pll: 'PLL', mem: 'Memory' };
/** Where in the computer it is how hot, in the robot's order. */
export const zones = (m: Meters) =>
  Object.entries(m.temperatures).map(([zone, heat]) => ({ name: ZONES[zone.toLowerCase()] ?? readable(zone), heat }));
export const offAt = (m: Meters) => m.off_at ?? m.slows_at ?? OFF;

/** The meters that say how the computer is doing. */
export function mainMeters(m: Meters): Meter[] {
  const used = 1 - m.memory[0] / Math.max(1, m.memory[1]);
  const list: Meter[] = [
    {
      key: 'load',
      name: 'CPU',
      value: percent(m.load),
      track: m.load,
      ...(m.slowed && { odd: 'Throttled' }),
      facts: [['Normal', 'Below 80%'], ['Cores', String(m.cores.length)]],
      what: `${m.slowed ? 'Throttled: too hot or undervoltage. ' : ''}Near 100%, video gets choppy. The safety program has priority and is not affected.`,
    },
    {
      key: 'memory',
      name: 'Memory',
      value: percent(used),
      track: used,
      ...(used > FULL && { odd: 'Almost full' }),
      facts: [['In use', `${bytes(m.memory[1] - m.memory[0])} of ${bytes(m.memory[1])}`], ['Normal', 'Below 90%']],
      what: `${m.gpu ? 'Shared with the GPU. ' : ''}When memory is full, the system ends a program and restarts it.`,
    },
  ]; // prettier-ignore
  if (m.gpu)
    list.push({
      key: 'gpu',
      name: 'GPU',
      value: m.gpu.asleep ? 'Idle' : percent(m.gpu.load),
      track: m.gpu.load,
      facts: [['Normal', 'Idle or near 0% until a program requests features']],
      what: 'Used for feature extraction from images and for your own GPU code. It powers down while no program uses it.',
    });
  if (m.temperature !== undefined) {
    const off = offAt(m);
    const slows = m.slows_at !== undefined && m.slows_at < off ? m.slows_at : undefined;
    const warmest = zones(m).sort((a, b) => b.heat - a.heat)[0];
    const now = `${Math.round(m.temperature)} C`;
    list.push({
      key: 'temperature',
      name: 'Temperature',
      value: warmest ? `${warmest.name} ${now}` : now,
      track: m.temperature,
      limits: [slows, off],
      ...(m.temperature > (slows ?? off) - HOT && { odd: 'Too hot' }),
      facts: [
        ...(warmest ? [['Warmest zone', warmest.name] as [string, string]] : []),
        ['Now', now],
        ['Normal', '40 C to 75 C'],
        ...(slows === undefined ? [] : [['Throttles at', `${Math.round(slows)} C`] as [string, string]]),
        ['Shuts down at', `${Math.round(off)} C`],
      ],
      what: 'If higher than normal, check the airflow around the computer.',
    });
  }
  return list;
}

const PROGRAMS: Record<string, string> = {
  guard: 'Safety program',
  motion: 'Walking program',
  web: 'Web server',
  camera: 'Camera program',
  lidar: 'Lidar program',
  recorder: 'Recorder',
  ros_bridge: 'ROS bridge',
  mcp: 'Assistant tools',
};
export const programs = (m: Meters) =>
  Object.entries(m.programs).map(([key, { load, memory, restarts }]) => ({
    key,
    name: PROGRAMS[key.replace(/^mcp@.*/, 'mcp')] ?? readable(key.replace('@', ' ')),
    load: Math.round(load * 100),
    memory: Math.round(memory / 1e6),
    restarts,
  }));

/** `silent`: the robot says of it that it gives nothing. */
export const sensorRows = (m: Meters, info: RobotInfo, silent: (name: string) => boolean) =>
  Object.entries(m.sensors ?? {}).map(([key, { rate, age, reconnects }]) => ({
    key,
    name: key === 'imu' ? 'IMU' : (info.sensors.find((s) => s.name === key)?.title ?? readable(key)),
    rate: rate?.toFixed(1),
    reconnects,
    odd: silent(key) || rate === 0,
    last: silent(key) ? 'Not responding' : rate === 0 ? 'No data' : rate === undefined && age === undefined ? 'Not in use'
      : age === undefined ? undefined : age < 0.1 ? 'Now' : `${age.toFixed(1)} s ago`,
  })); // prettier-ignore

/** What the safety program counts, as far as it tells. */
export const counters = (m: Meters) =>
  ([['Missed cycles', 'rounds_late'], ['Late motion commands', 'plans_missed'], ['Servo timeouts', 'readings_failed'], ['Corrupt messages', 'bad_checksums']] as const)
    .map(([name, key]) => ({ name, count: m.counters?.[key] ?? 0 })); // prettier-ignore

type Fact = [label: string, value: string | undefined];
const clock = (at: readonly [number, number] | undefined) => at && `${mega(at[0])} of ${mega(at[1])} MHz`;
/** Only what this computer can tell. */
const told = (list: Fact[]) => list.filter(([, value]) => value !== undefined);
export const system = (m: Meters) =>
  told([['CPU frequency', clock(m.clock)], ['GPU frequency', clock(m.gpu?.clock)], ['Uptime', lasting(m.up)]]); // prettier-ignore
export const power = (m: Meters) =>
  told([
    ['Input voltage', m.input_voltage === undefined ? undefined : `${m.input_voltage.toFixed(2)} V`],
    ['Input power', m.input_power === undefined ? undefined : `${m.input_power.toFixed(1)} W`],
  ]);
export const networks = (m: Meters) =>
  Object.entries(m.network).map(([name, n]) => ({
    name,
    facts: told([['Sent', `${bytes(n.sent)}/s`], ['Received', `${bytes(n.received)}/s`], ['Disconnects', String(n.again)]]),
  })); // prettier-ignore
export const storage = ({ storage: card }: Meters) =>
  card && { text: `${bytes(card[1] - card[0])} of ${bytes(card[1])}`.replace(/ (\w+) of (.* \1)$/, ' of $2'), share: 1 - card[0] / Math.max(1, card[1]), full: card[0] < RECORDS }; // prettier-ignore
