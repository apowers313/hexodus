// The meters of the robot's computer in words: a few for everybody, the rest for finding a fault.
import type { Meters, RobotInfo } from '../contract/http.ts';
import { count, numbered, readable } from './words.ts';

export interface Meter {
  key: string;
  name: string;
  value: string;
  /** of a bar, 0 to 1 */
  share?: number;
  /** drawn as a line over the last minutes */
  track?: number;
  /** degrees Celsius: line and bar have the color of the temperature */
  heat?: number;
  /** the highest temperature of what is measured */
  limit?: number;
  /** what a line at its top stands for; without it the line fills its own height */
  most?: number;
  /** why somebody should look at it */
  odd?: string;
  what: string;
  from: string;
  normal: string;
}
export interface Group {
  name: string;
  meters: Meter[];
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

/** The meters that say how the computer is doing. */
export function mainMeters(m: Meters): Meter[] {
  const used = 1 - m.memory[0] / Math.max(1, m.memory[1]);
  const list: Meter[] = [
    {
      key: 'load',
      name: 'Processor',
      value: percent(m.load),
      share: m.load,
      track: m.load,
      most: 1,
      ...(m.slowed && { odd: 'Slowed down' }),
      what: `How much of the processor is in use, over all of its ${m.cores.length} cores.${m.slowed ? ' It runs slower than usual now, because it is too hot or its supply is weak.' : ''}`,
      from: 'Counted by its system, over the last seconds.',
      normal: 'Below 80%. When it stays near 100%, pictures get rare. The safety program goes first and is not slowed.',
    },
    {
      key: 'memory',
      name: 'Memory',
      value: percent(used),
      share: used,
      track: used,
      most: 1,
      ...(used > FULL && { odd: 'Almost full' }),
      what: `${bytes(m.memory[1] - m.memory[0])} of ${bytes(m.memory[1])} are in use. ${m.gpu ? 'The GPU has no memory of its own and shares this one.' : ''}`,
      from: 'Counted by its system.',
      normal: 'Below 90%. When it is full, the system ends a program, and the program starts again.',
    },
  ];
  if (m.gpu)
    list.push({
      key: 'gpu',
      name: 'GPU',
      value: m.gpu.asleep ? 'Asleep' : percent(m.gpu.load),
      share: m.gpu.load,
      track: m.gpu.load,
      most: 1,
      what: m.gpu.asleep
        ? 'The graphics processor switches itself off while no program uses it.'
        : 'How much of the graphics processor is in use. It finds the features in pictures, and runs your own GPU code.',
      from: 'Told by its driver, for one moment. It is not woken to be measured.',
      normal: 'Asleep or near 0% until a program asks for features.',
    });
  if (m.temperature !== undefined) {
    const point = Math.min(m.slows_at ?? Infinity, m.off_at ?? Infinity);
    const known = Number.isFinite(point);
    const off = m.off_at !== undefined && m.off_at <= (m.slows_at ?? Infinity);
    const rule = !known ? '' : off ? ` At ${Math.round(point)} C it switches itself off.` : ` From ${Math.round(point)} C on it works slower to cool down.`; // prettier-ignore
    list.push({
      key: 'temperature',
      name: 'Temperature',
      value: `${Math.round(m.temperature)} C`,
      share: Math.min(1, m.temperature / (known ? point : 100)),
      track: m.temperature,
      heat: m.temperature,
      limit: m.off_at ?? m.slows_at,
      most: known ? point : 100,
      ...(known && m.temperature > point - HOT && { odd: 'Too hot' }),
      what: `The hottest place in the computer.${rule}`,
      from: 'Measured inside the chips.',
      normal: '40 C to 75 C. If it rises further, look whether air reaches the computer.',
    });
  }
  return list;
}

const PROGRAMS: Record<string, string> = {
  guard: 'Safety program',
  motion: 'Walking program',
  web: 'Page',
  camera: 'Camera program',
  lidar: 'Lidar program',
  recorder: 'Recorder',
  ros_bridge: 'ROS bridge',
  mcp: "Assistant's tools",
};
const MOST_SERVOS = 6;

/** Everything else, by where one would look for the fault. A group with nothing in it is left out. */
export function moreMeters(m: Meters, info: RobotInfo): Group[] {
  const c = (name: string) => m.counters?.[name] ?? 0;
  const groups: Group[] = [];
  const add = (name: string, meters: (Meter | false | undefined)[]) => {
    const list = meters.filter((one) => one !== false && one !== undefined);
    if (list.length) groups.push({ name, meters: list });
  };
  add('Computer', [
    {
      key: 'cores',
      name: 'Each core',
      value: m.cores.map(percent).join(', '),
      what: 'One core at 100% for a long time is one program that works without a pause, though the whole looks idle.',
      from: 'Counted by its system, over the last seconds.',
      normal: 'On a Jetson Nano the last core belongs to safety and walking.',
    },
    m.clock && {
      key: 'clock',
      name: 'Speed of the processor',
      value: `${mega(m.clock[0])} of ${mega(m.clock[1])} MHz`,
      track: m.clock[0],
      ...(m.slowed && { odd: 'Slowed down' }),
      what: 'How fast it runs now, and the most it may at this moment. The computer lowers the most when it is too hot or its supply gets weak.',
      from: 'Told by its system.',
      normal: 'The second number stays the same.',
    },
    m.gpu?.clock && {
      key: 'gpu clock',
      name: 'Speed of the GPU',
      value: `${mega(m.gpu.clock[0])} of ${mega(m.gpu.clock[1])} MHz`,
      what: 'How fast it runs now, and the most it may at this moment.',
      from: 'Told by its driver.',
      normal: 'Low while there is little to do. With a small supply the most is kept low.',
    },
    Object.keys(m.temperatures).length > 1 && {
      key: 'temperatures',
      name: 'Temperature by place',
      limit: m.off_at ?? m.slows_at,
      value: Object.entries(m.temperatures).map(([place, heat]) => `${place} ${Math.round(heat)} C`).join(', '),
      what: 'Where in the computer it is hot. The names are those of its maker.',
      from: 'Measured inside the chips.',
      normal: 'All within about 10 degrees of each other.',
    },
    {
      key: 'up',
      name: 'Running for',
      value: lasting(m.up),
      what: 'Time since the computer started. If it is shorter than you expect, the computer has restarted by itself.',
      from: 'Counted by its system.',
      normal: 'Since you turned the robot on.',
    },
  ]); // prettier-ignore
  add('Power', [
    m.input_voltage !== undefined && {
      key: 'input_voltage',
      name: 'Supply of the computer',
      value: `${m.input_voltage.toFixed(2)} V${m.input_power === undefined ? '' : `, ${m.input_power.toFixed(1)} W`}`,
      track: m.input_voltage,
      what: 'What reaches the computer from the converter in the robot, and what it uses. If it falls too far, the computer turns off at once.',
      from: 'Measured on the computer, for one moment.',
      normal: 'On a Jetson Nano 4.75 to 5.25 V, and 3 to 10 W.',
    },
    m.battery_lowest !== undefined && {
      key: 'battery_lowest',
      name: 'Battery, lowest in the last minute',
      value: `${m.battery_lowest.toFixed(1)} V`,
      track: m.battery_lowest,
      what: 'A battery that is weak or old falls far for a moment when the servos pull.',
      from: 'Measured on the control board once a second.',
      normal: 'Within half a volt of the value on Home.',
    },
  ]); // prettier-ignore
  add('Card', [
    m.storage && {
      key: 'storage',
      name: 'Space in use',
      value: `${bytes(m.storage[1] - m.storage[0])} of ${bytes(m.storage[1])}`,
      share: 1 - m.storage[0] / Math.max(1, m.storage[1]),
      ...(m.storage[0] < RECORDS && { odd: 'Almost full' }),
      what: 'Space on the memory card for recordings, pictures and updates.',
      from: 'Told by its system.',
      normal: 'At least 2 GB free. With less nothing is recorded.',
    },
    m.writing !== undefined && {
      key: 'writing',
      name: 'Writing now',
      value: `${bytes(m.writing)}/s`,
      track: m.writing,
      what: `How much is written to the card. ${bytes(m.written ?? 0)} since the computer started. A card wears out by being written.`,
      from: 'Counted by its system, for the whole card.',
      normal: 'About 0.1 MB/s while the motors are on, and near 0 otherwise.',
    },
  ]); // prettier-ignore
  add(
    'Network',
    Object.entries(m.network).flatMap(([name, n]): Meter[] => [
      {
        key: `${name} rate`,
        name: `Data over ${name}`,
        value: `${bytes(n.sent)}/s out, ${bytes(n.received)}/s in`,
        track: n.sent,
        what: 'What the robot sends and receives. Pictures need the most.',
        from: 'Counted by its network card, over the last seconds.',
        normal: 'Below 0.1 MB/s without pictures, about 0.5 MB/s with them.',
      },
      {
        key: `${name} again`,
        name: `Connection of ${name} lost`,
        value: count(n.again, 'time', 'times'),
        what: `How often the robot lost its network and found it again since it started. ${count(n.errors, 'packet was', 'packets were')} broken.`,
        from: 'Counted by its system.',
        normal: '0. If it grows, the robot is far from the Wi-Fi, or two access points compete.',
      },
    ]),
  ); // prettier-ignore
  const titles: Record<string, string> = Object.fromEntries(info.sensors.map((s) => [s.name, s.title]));
  add('Sensors', [
    ...Object.entries(m.sensors ?? {}).map(([name, s]): Meter => {
      const own = info.sensors.find((one) => one.name === name);
      const rests = s.rate === undefined && s.age === undefined;
      return {
        key: `sensor ${name}`,
        name: name === 'imu' ? 'Motion sensor' : (titles[name] ?? readable(name)),
        value: rests
          ? 'Nobody looks at it'
          : [s.rate !== undefined && `${s.rate.toFixed(s.rate < 20 ? 1 : 0)} a second`, s.age !== undefined && (s.age < 0.1 ? 'newest just now' : `newest ${s.age.toFixed(1)} s old`)].filter(Boolean).join(', '),
        ...(s.rate === 0 && { odd: 'Silent' }),
        what: rests
          ? 'It is measured only while a page or a program reads it, because reading costs work. Open its screen in another window to see its numbers here.'
          : 'How many new items come in a second, and how old the newest one is.',
        from: 'Seen by the program of this page as the items go by.',
        normal: name === 'imu' ? 'About 114 a second, less than 0.1 s old.' : own ? `About ${own.rate} a second, less than 0.5 s old.` : 'Steady.',
      };
    }),
    m.usb_again !== undefined && {
      key: 'usb_again',
      name: 'USB connected again',
      value: count(m.usb_again, 'time', 'times'),
      what: 'How often a device on a USB cable, such as the camera, vanished and came back since the computer started. One loss can count twice.',
      from: 'Worked out from the numbers that its system gives to USB devices.',
      normal: '0. If it grows, check the plug and the cable of the camera.',
    },
  ]); // prettier-ignore
  if (m.counters && Object.keys(m.counters).length)
    add('Safety program', [
      {
        key: 'rounds_late',
        name: 'Missed rounds',
        value: String(c('rounds_late')),
        what: `The safety program works in rounds of ${Math.round(info.round_seconds * 1000)} ms. This counts how often one was left out because the round before took too long. The longest lasted ${(c('longest_round_us') / 1000).toFixed(1)} ms, its waiting included.`,
        from: 'Counted by the safety program.',
        normal: '0, and the longest is at most 2 ms above the length of a round.',
      },
      {
        key: 'plans_missed',
        name: 'Missed plans',
        value: String(c('plans_missed')),
        what: 'How often the walking program was late with its next step. A few in a row stop the robot.',
        from: 'Counted by the safety program.',
        normal: 'A few when walking begins.',
      },
      {
        key: 'readings_failed',
        name: 'Lost answers',
        value: String(c('readings_failed')),
        track: c('readings_failed'),
        what: 'Questions to servos that got no answer, over all servos. Below stand the servos that lost most.',
        from: 'Counted by the safety program since it started.',
        normal: '1 to 8 in a minute while the motors are on. That was measured on one robot.',
      },
      ...Object.entries(m.lost ?? {})
        .filter(([, lost]) => lost > 0)
        .sort(([, a], [, b]) => b - a)
        .slice(0, MOST_SERVOS)
        .map(([name, lost]): Meter => {
          const joint = info.joints.find((j) => j.name === name);
          return {
            key: `lost ${name}`,
            name: joint ? numbered(joint) : readable(name),
            value: count(lost, 'lost answer', 'lost answers'),
            what: 'Questions that this servo did not answer.',
            from: 'Counted by the safety program since it started.',
            normal: 'Much the same for all servos. If one has many more, check its plug, and that of the servo before it on the same cable.',
          };
        }),
      {
        key: 'bad_checksums',
        name: 'Broken messages',
        value: String(c('bad_checksums')),
        what: 'Messages from the control board that arrived damaged.',
        from: 'Counted by the safety program since it started.',
        normal: '0. If it grows, check the USB cable of the control board.',
      },
    ]); // prettier-ignore
  add(
    'Programs of the robot',
    Object.entries(m.programs).map(([name, p]) => ({
      key: `program ${name}`,
      name: PROGRAMS[name.replace(/^mcp@.*/, 'mcp')] ?? readable(name.replace('@', ' ')),
      value: `${percent(p.load)} of a core, ${bytes(p.memory)}`,
      ...(p.memory_limit !== undefined && { share: Math.min(1, p.memory / p.memory_limit) }),
      ...(p.restarts ? { odd: p.restarts > 1 ? `Restarted ${p.restarts} times` : 'Restarted' } : {}),
      what: `Running for ${lasting(p.runs)}.${p.memory_limit === undefined ? '' : ` It may use ${bytes(p.memory_limit)} of memory. With more it is ended and starts again.`}${p.restarts ? ' It ended and started again by itself or because you restarted it.' : ''}`,
      from: 'Counted by its system. Restarts are looked for once a minute, since the page of the robot runs.',
      normal: 'Running about as long as the others. If one has restarted, download the logs: they say why.',
    })),
  ); // prettier-ignore
  return groups;
}
