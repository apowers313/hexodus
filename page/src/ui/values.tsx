// The rows with one value for each part, and what a click on a value explains: what it is, what it is made from, how old it is.
import type { ReactNode } from 'react';
import { clock } from '../robot/media.ts';
import { limbWords } from '../robot/moves.ts';
import { direction, SCAN } from '../robot/sensors.ts';
import {
  blind,
  bodyUnknown,
  deg,
  faultCount,
  type Level,
  numbered,
  other,
  stateWords,
  isDown,
  upper,
  nameOf,
} from '../robot/words.ts';
import { type App, useApp, useFeed } from './app.ts';
import { Mark, Open } from './buttons.tsx';
import { EndVideo } from './video.tsx';
import { COMPUTER_LIMIT, temps } from './temp.tsx';
import { cameraOf, nearestTo, scannerOf } from './pictures.tsx';

export type Topic =
  | 'state'
  | 'who'
  | 'link'
  | 'faults'
  | 'video'
  | 'legs'
  | 'limb'
  | 'camera'
  | 'lidar'
  | 'tilt'
  | 'battery'
  | 'computer'
  | 'network'
  | 'speed';

export const NONE = 'No data';
/** A value with its age: plain while fresh, with its age when older than three periods, gone after ten. */
export function aged(text: string | undefined, age: number | undefined, period: number): string {
  if (text === undefined || age === undefined || age < -0.5 || age > 10 * period) return NONE;
  return age > 3 * period ? `${text}, ${Math.round(age)} s ago` : text;
}
const ago = (seconds: number) => `${Math.max(0, seconds).toFixed(1)} s old.`;

export const servosOf = (app: App) => app.info.joints.flatMap((joint, i) => (joint.direct ? [] : [{ joint, i }]));
export const limbOf = (app: App) => app.info.joints.flatMap((joint, i) => (joint.direct ? [{ joint, i }] : []));
export const servosName = (app: Pick<App, 'info'>) => (app.info.legs.length ? 'Legs' : 'Servos');
/** The board reads the health of one servo after the other; a full turn takes about this long. */
export const HEALTH_PERIOD = 1.6;
export function heatText(app: App, i: number): string {
  const { state } = app;
  const heat = state?.temperature[i];
  if (bodyUnknown(app.view) || !state || typeof heat !== 'number') return NONE;
  return aged(`${Math.round(heat)} C`, state.now - (state.health_taken[i] ?? 0), HEALTH_PERIOD);
}
/** The warmest servo, measured by how near it is to its own limit. */
export function warmest(app: App) {
  const heat = (i: number) => app.state?.temperature[i] ?? -Infinity;
  return servosOf(app).sort((a, b) => heat(b.i) - heat(a.i))[0];
}
export function batteryText(app: App, both = false): string {
  const { state } = app;
  const volts = state?.battery.judged ?? state?.battery.voltage;
  if (bodyUnknown(app.view) || !state || volts === undefined) return NONE;
  const { charge } = state.battery;
  const text = charge === undefined ? '' : `${charge}%`;
  return aged(
    text && !both ? text : `${text && `${text}, `}${volts.toFixed(1)} V`,
    state.now - (state.battery.taken ?? 0),
    1,
  );
}
type Net = NonNullable<ReturnType<App['computer']>>['network'];
export const networkText = (network: Net) =>
  network?.bars === undefined
    ? network
      ? 'Connected'
      : 'No network'
    : (['', 'Weak', 'Fair', 'Good', 'Strong'][network.bars] ?? '');
/** The slowest and the fastest: what the robot walks at now, out of what it may. */
export function speedText(app: App): string {
  const { state, info } = app;
  if (bodyUnknown(app.view) || !state) return NONE;
  const [x = 0, , turn = 0] = info.max_speed ?? [];
  const [vx = 0, vy = 0, w = 0] = state.status === 'moving' ? (state.wish?.velocity ?? []) : [];
  if (w && !vx && !vy) return `${Math.abs(deg(w))} of ${deg(turn)} deg/s`;
  return `${Number(Math.hypot(vx, vy).toFixed(3))} of ${x} m/s`;
}
export const tiltText = (app: App) => {
  const { state, view } = app;
  if (bodyUnknown(view) || !state?.tilt) return NONE;
  return `${deg(Math.hypot(...state.tilt))} deg`;
};
export const tiltWords = (tilt: readonly [number, number]) => {
  const [roll, pitch] = [deg(tilt[0]), deg(tilt[1])];
  const words = [
    pitch && `${Math.abs(pitch)} deg ${pitch > 0 ? 'forward' : 'back'}`,
    roll && `${Math.abs(roll)} deg ${roll > 0 ? 'right' : 'left'}`,
  ];
  return words.filter(Boolean).join(', ') || 'Level';
};
export function useNearest(every = 1000): { text: string; age?: number; rate: number } {
  const app = useApp();
  const reading = useFeed(scannerOf(app.info)?.name, SCAN, every);
  if (blind(app.view) || !reading.item || (reading.age ?? 99) > 10) return { text: NONE, rate: 0 };
  // An item grows older until the next one is asked for.
  if ((reading.age ?? 0) > 1 + every / 1000) return { text: 'Paused', age: reading.age, rate: 0 };
  const near = nearestTo(app, reading.item);
  return {
    text: near ? `${near[1].toFixed(2)} m ${direction(near[0])}` : 'Nothing near',
    age: reading.age,
    rate: reading.rate,
  };
}
export const limbText = (app: App) =>
  bodyUnknown(app.view) || !app.state ? NONE : isDown(app.state) ? 'Motors off' : limbWords(app.info, app.state);

/** What the camera does. Whether another page looks through it the robot does not say. */
export function cameraText({ recorder, faultList, info, view }: App): string {
  const seconds = recorder.seconds();
  if (blind(view) || faultList.some((f) => f.parts.includes(cameraOf(info)?.name ?? ''))) return NONE;
  return seconds === undefined ? 'Not in use' : `Recording video, ${clock(seconds)}`;
}

// ---------------------------------------------------------------- the rows on Home

interface PartRow {
  topic: Topic;
  name: string;
  value: string;
  level?: Level;
  to: string;
  part?: string;
  /** the highest temperature of it */
  limit?: number;
}
export function usePartRows(): PartRow[] {
  const app = useApp();
  const { info, faultList, view } = app;
  const near = useNearest();
  const computer = app.computer();
  const level = (names: string[]): Level | undefined => {
    const levels = faultList.filter((f) => f.parts.some((p) => names.includes(p))).map((f) => f.level);
    return levels.includes('warning') ? 'warning' : levels[0];
  };
  const rows: PartRow[] = [];
  const servos = servosOf(app);
  if (servos.length) {
    const top = warmest(app);
    rows.push({ topic: 'legs', name: servosName(app), value: bodyUnknown(view) || !top ? NONE : top.joint.temperature ? heatText(app, top.i) : String(servos.length), level: level(servos.map((s) => s.joint.name)), limit: top?.joint.temperature?.[1], to: `/legs/${top?.joint.name ?? ''}`, part: 'legs' });
  } // prettier-ignore
  const limb = limbOf(app);
  if (limb.length)
    rows.push({
      topic: 'limb',
      name: 'Arm',
      value: limbText(app),
      level: level(limb.map((s) => s.joint.name)),
      to: '/arm',
      part: 'limb',
    });
  const camera = cameraOf(info);
  if (camera)
    rows.push({
      topic: 'camera',
      name: camera.title,
      value: cameraText(app),
      level: level([camera.name]),
      to: '/camera',
      part: 'camera',
    });
  const scanner = scannerOf(info);
  if (scanner)
    rows.push({
      topic: 'lidar',
      name: scanner.title,
      value: near.text,
      level: level([scanner.name]),
      to: '/lidar',
      part: 'lidar',
    });
  rows.push({ topic: 'tilt', name: 'Tilt', value: tiltText(app), level: level(['tilt']), to: '/sensors' });
  if (info.battery)
    rows.push({
      topic: 'battery',
      name: 'Battery',
      value: batteryText(app, true),
      level: level(['battery']),
      to: '/sensors',
    });
  const heat = computer?.temperature;
  rows.push({
    topic: 'computer',
    name: 'Computer',
    value:
      blind(view) || !computer
        ? NONE
        : heat === undefined
          ? `${Math.round(computer.load * 100)}% load`
          : `${Math.round(heat)} C`,
    limit: COMPUTER_LIMIT,
    to: '/computer',
  });
  if (computer?.network ?? !computer)
    rows.push({
      topic: 'network',
      name: 'Network',
      value: blind(view) || !computer ? NONE : view.weak ? 'Weak' : networkText(computer.network),
      level: level(['network']),
      to: '/sensors',
    });
  return rows;
}
export function PartsList({ lit, setLit }: { lit: string; setLit: (part: string) => void }) {
  const { go } = useApp();
  const ask = useExplain();
  return (
    <ul className="parts">
      {usePartRows().map(({ topic, name, value, level, to, part, limit }) => (
        <li
          key={topic}
          className={part && (lit === part || (part === 'legs' && lit.includes('-'))) ? 'lit' : ''}
          onPointerEnter={() => setLit(part ?? '')}
          onPointerLeave={() => setLit('')}
        >
          <button type="button" className="rowlink" onClick={() => go(to)}>
            <b>{name}</b>
            <i className="chev" />
          </button>
          <button
            type="button"
            className="val"
            aria-label={`${name}: ${value}. What this means.`}
            onClick={(e) => ask(topic, e.currentTarget)}
          >
            <span>{temps(value, limit)}</span>
          </button>
          {level && <Mark level={level} />}
        </li>
      ))}
    </ul>
  );
}

// ---------------------------------------------------------------- explanations

export function useExplain() {
  const { pop } = useApp();
  return (topic: Topic, near: HTMLElement) =>
    pop({ near, ask: false, label: 'Explanation', body: <Explain topic={topic} /> });
}
function Explain({ topic }: { topic: Topic }) {
  const app = useApp();
  const [title, value, what, how, to, name] = useAbout(topic);
  const limit = topic === 'computer' ? COMPUTER_LIMIT : warmest(app)?.joint.temperature?.[1];
  const silent = BODY.includes(topic) && bodyUnknown(app.view);
  const dark = (blind(app.view) && topic !== 'link') || silent;
  return (
    <>
      <h2>
        {title}
        <b>{dark && topic !== 'state' ? NONE : temps(value, limit)}</b>
      </h2>
      {dark ? (
        <p>{blind(app.view) ? 'The robot is not responding.' : 'The control board does not answer.'}</p>
      ) : (
        what && <div>{typeof what === 'string' ? temps(what, limit) : what}</div>
      )}
      {!dark && how && <p className="how">{how}</p>}
      {to && <Open to={to}>{`Open ${name ?? title}`}</Open>}
    </>
  );
}
const BODY: Topic[] = ['legs', 'limb', 'tilt', 'battery', 'speed'];
type About = [title: string, value: string, what?: ReactNode, how?: string, to?: string, name?: string];
const CHECK = ['/settings/check', 'System check'] as const;
const SENSORS = ['/sensors', 'Sensors'] as const;
/** By the word in the bar. What is missing here is a movement. */
const STATES: Record<string, string> = {
  'Motors off': 'The robot lies on its belly, and its joints move freely.',
  'Motors on': 'The motors hold the joints, but the robot does not stand.',
  Standing: 'The motors are on and hold the robot up.',
  'Stopping...': 'The robot comes to rest. Its motors stay on.',
  'Cooling down': 'A servo got too hot. The robot can stand up again when it has cooled.',
  'Battery empty': 'The robot does not stand up before its battery is charged.',
  'Servo power off': 'The control board runs, but the servos have no power.',
  'Control board silent': 'The control board does not answer.',
  'No data': 'The control board does not answer.',
};
function useAbout(topic: Topic): About {
  const app = useApp();
  const { view, state, info, faultList, recorder } = app;
  const near = useNearest();
  const computer = app.computer();
  const top = warmest(app);
  const now = state?.now ?? 0;
  const limits = info.battery;
  switch (topic) {
    case 'state': {
      const word = stateWords(view)[1];
      const why = state?.status !== 'stopped' ? (STATES[word] ?? 'The robot moves. STOP halts it.') : isDown(state) ? "Motors are off. The robot can't stand up until you clear the stop."
        : "Motors are on. The robot can't move until you clear the stop. It lies down by itself if a motor overheats or the battery runs low."; // prettier-ignore
      return ['State', word, why, 'Updated 10 times a second.', ...CHECK];
    }
    case 'who':
      return [
        'In control',
        other(view)?.name ?? (state?.holder ? nameOf(state.holder) : 'Nobody'),
        'Only one computer or program can move the robot at a time. Stop works from all of them.',
        'Reported by the robot.',
      ];
    case 'link':
      return [
        'Connection',
        view.link === 'on' ? `${view.delay} ms` : 'No connection',
        'The time for a message to reach the robot and come back. Driving needs less than 500 ms.',
        'Measured twice a second. The middle one of the last 5 s is shown: a single late answer is normal.',
        ...CHECK,
      ];
    case 'faults':
      return ['Faults', faultCount(faultList), faultList.map((f) => <p key={f.key}><b>{upper(f.level)}:</b> {temps(`${f.title}. ${f.more}`, f.limit)}</p>), undefined, '/faults']; // prettier-ignore
    case 'video':
      return [
        'Video',
        clock(recorder.seconds() ?? 0),
        <>
          <p>The robot records a video with its camera. It goes on when this page is closed.</p>
          <EndVideo done={() => app.pop(null)} />
        </>,
        'Kept on the robot.',
        '/media',
        'Media',
      ];
    case 'legs': {
      if (!top) return [servosName(app), NONE];
      const { joint, i } = top;
      const t = joint.temperature;
      const rule = t && ` The robot does not walk from ${t[0]} C on, and lies down at ${t[1]} C.`;
      if (!t)
        return [
          servosName(app),
          String(servosOf(app).length),
          'These servos do not tell their temperature.',
          undefined,
          `/legs/${joint.name}`,
        ];
      return [
        servosName(app),
        heatText(app, i),
        `The warmest motor: ${numbered(joint)}.${rule ?? ''}`,
        `Each servo is read every ${HEALTH_PERIOD} s. ${ago(now - (state?.health_taken[i] ?? 0))}`,
        `/legs/${joint.name}`,
      ];
    }
    case 'limb':
      return [
        'Arm',
        limbText(app),
        'The pose of the arm on top. It carries the gripper and the camera.',
        ago(0.1),
        '/arm',
      ];
    case 'camera':
      return [
        'Camera',
        cameraText(app),
        'The camera runs only while a screen shows its picture or a video is recorded.',
        undefined,
        '/camera',
      ];
    case 'lidar': {
      const dark = scannerOf(info)?.blind?.length ? ', or anything in its blind spot' : '';
      return [
        'Lidar',
        near.text,
        `The nearest object that the lidar sees. It can't see stairs or low objects${dark}.`,
        near.age === undefined ? 'No scan has arrived.' : `Last scan ${near.age.toFixed(1)} s ago.`,
        '/lidar',
      ];
    }
    case 'tilt':
      return [
        'Tilt',
        state?.tilt ? tiltWords(state.tilt) : NONE,
        `How far the body leans. The robot stops past ${deg(info.max_tilt)} deg.`,
        `Worked out from the motion sensor on the control board. ${ago(0.1)}`,
        ...SENSORS,
      ];
    case 'battery':
      return [
        'Battery',
        batteryText(app, true),
        limits &&
          `${state?.battery.charge === undefined ? '' : 'About what is left, worked out from the voltage. '}Walking stops at ${limits.refuse_walk.toFixed(1)} V. The robot lies down at ${limits.lie_down.toFixed(1)} V.${limits.warning === undefined ? '' : ` It warns below ${limits.warning}%; change that under Settings, Robot settings.`}`,
        `At 0% the robot must lie down. The percentage follows slowly, so that it stays calm while the robot walks. The voltage is averaged over 10 s. ${ago(now - (state?.battery.taken ?? 0))}`,
        ...SENSORS,
      ];
    case 'computer': {
      if (!computer) return ['Computer', NONE];
      const free = computer.storage[0] / 1e9;
      return [
        'Computer',
        computer.temperature === undefined ? computer.title : `${Math.round(computer.temperature)} C`,
        `${computer.title}. ${free.toFixed(1)} GB of storage are free, and ${Math.round(100 * (1 - computer.memory[0] / Math.max(1, computer.memory[1])))}% of the memory is used.`,
        'Read every 2 s.',
        '/computer',
        'Computer',
      ];
    }
    case 'network':
      return [
        'Network',
        view.weak ? 'Weak' : networkText(computer?.network),
        computer?.network?.name
          ? `How well the robot receives the Wi-Fi network ${computer.network.name}${computer.network.signal === undefined ? '' : `: ${computer.network.signal} dBm. Nearer to 0 is stronger; below -75 is weak`}.`
          : 'How the robot is connected.',
        'Read every 2 s.',
        ...SENSORS,
      ];
    case 'speed':
      return [
        'Speed',
        speedText(app),
        'How fast the robot walks, and the limit in its settings.',
        'Worked out from the commands, not measured.',
      ];
  }
}
