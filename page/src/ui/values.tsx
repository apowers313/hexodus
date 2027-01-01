// The rows with one value for each part, and what a click on a value explains: what it is, what it is made from, how old it is.
import type { ReactNode } from 'react';
import { clock } from '../robot/media.ts';
import { signalOf } from '../robot/live.ts';
import { limbWords } from '../robot/moves.ts';
import { direction, SCAN } from '../robot/sensors.ts';
import { blind, bodyUnknown, deg, type Level, other, stateWords, isDown, nameOf, numbered } from '../robot/words.ts';
import { type App, useApp, useFeed } from './app.ts';
import { Mark } from './buttons.tsx';
import { Facts } from './table.tsx';
import { EndVideo } from './video.tsx';
import { COMPUTER_LIMIT, temps } from './temp.tsx';
import { cameraOf, nearestTo, scannerOf } from './pictures.tsx';

export type Topic =
  | 'state'
  | 'signal'
  | 'video'
  | 'servo'
  | 'legs'
  | 'limb'
  | 'camera'
  | 'lidar'
  | 'tilt'
  | 'battery'
  | 'computer'
  | 'speed';

export const NONE = 'No data';
/** A value with its age: plain while fresh, with its age when older than three periods, gone after ten. */
export function aged(text: string | undefined, age: number | undefined, period: number): string {
  if (text === undefined || age === undefined || age < -0.5 || age > 10 * period) return NONE;
  return age > 3 * period ? `${text}, ${Math.round(age)} s ago` : text;
}
const ago = (seconds: number) => (seconds < 1 ? 'Less than 1 s ago' : `${Math.round(seconds)} s ago`);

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
/** The servo nearest to its own highest temperature. */
export function warmest(app: App, among = app.info.joints.map((joint, i) => ({ joint, i }))) {
  const share = ({ joint, i }: (typeof among)[0]) => (app.state?.temperature[i] ?? 0) / (joint.temperature?.[1] ?? 80);
  return among.toSorted((a, b) => share(b) - share(a))[0];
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
/** The blend of Wi-Fi and latency. "Signal" names nothing else on the page. */
export const signalNow = (app: App) => signalOf(app.view, app.strength());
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
    text: near ? `${near[1].toFixed(2)} m ${direction(near[0])}` : 'None',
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
    const top = warmest(app, servosOf(app));
    rows.push({ topic: 'legs', name: servosName(app), value: bodyUnknown(view) || !top ? NONE : top.joint.temperature ? heatText(app, top.i) : String(servos.length), level: level(servos.map((s) => s.joint.name)), limit: top?.joint.temperature?.[1], to: `/servos/${top?.joint.name ?? ''}`, part: 'legs' });
  } // prettier-ignore
  const limb = limbOf(app);
  if (limb.length)
    rows.push({
      topic: 'limb',
      name: 'Arm',
      value: limbText(app),
      level: level(limb.map((s) => s.joint.name)),
      to: `/servos/${limb[0]?.joint.name ?? ''}`,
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
          ? `${Math.round(computer.load * 100)}% CPU`
          : `${Math.round(heat)} C`,
    limit: COMPUTER_LIMIT,
    to: '/computer',
  });
  rows.push({
    topic: 'signal',
    name: 'Signal',
    value: signalNow(app).word,
    level: level(['network']),
    to: '/computer',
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
            aria-label={`${name}: ${value}`}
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
    pop({ near, ask: false, label: 'Details', body: <Explain topic={topic} /> });
}
interface About {
  title: string;
  value: string;
  /** what the value and its name do not say */
  text?: ReactNode;
  facts?: [label: string, value: ReactNode][];
  to?: string;
  /** the name of that screen, where it is not the title */
  name?: string;
  /** the highest temperature of it */
  limit?: number | undefined;
}
function Explain({ topic }: { topic: Topic }) {
  const { view, go } = useApp();
  const { title, value, text, facts = [], to, name = title, limit } = useAbout(topic);
  const dark = topic !== 'signal' && blind(view);
  const silent = !dark && BODY.includes(topic) && bodyUnknown(view);
  // of these two the last reading is told, with its age
  const last = dark && (topic === 'servo' || topic === 'battery');
  const list = silent || (dark && !last) ? [] : facts;
  return (
    <>
      <h2>
        {title}
        <b>{(dark || silent) && topic !== 'state' ? NONE : temps(value, limit)}</b>
      </h2>
      {dark || silent ? <p>{dark ? 'Robot not responding.' : 'Control board not responding.'}</p> : text && <div>{text}</div>}
      {list.length > 0 && (
        <Facts list={list.map(([label, v]) => [label, typeof v === 'string' ? temps(v, limit) : v] as const)} />
      )}
      {to && (
        <button type="button" className="way" onClick={() => go(to)}>
          Open {name}
          <i className="chev" />
        </button>
      )}
    </>
  ); // prettier-ignore
}
const BODY: Topic[] = ['servo', 'legs', 'limb', 'tilt', 'battery', 'speed'];
/** By the word in the strip. What is missing here is a movement. */
const STATES: Record<string, string> = {
  'Motors off': 'The robot is lying down. Its joints move freely.',
  'Motors on': 'The motors hold the joints. The robot is lying down.',
  Standing: 'The motors are on and hold the robot up.',
  'Stopping...': 'The robot is coming to a stop. Its motors stay on.',
  'Cooling down': 'A servo overheated. The robot can stand up again once it has cooled.',
  'Battery empty': 'Charge the battery before standing up.',
  'Servo power off': 'The control board is on, but the servos have no power.',
  'Control board silent': 'Control board not responding.',
  'No data': 'Control board not responding.',
};
/** One servo, as its temperature: what it may get, and when it was read. */
function aboutServo(app: App, title: string, { joint, i }: { joint: App['info']['joints'][0]; i: number }): About {
  const { state, live } = app;
  const heat = state?.temperature[i];
  const t = joint.temperature;
  const to = `/servos/${joint.name}`;
  if (!t) return { title, value: String(servosOf(app).length), text: 'These servos report no temperature.', to, name: 'Servos' }; // prettier-ignore
  return {
    title,
    value: heatText(app, i),
    limit: t[1],
    facts: [
      ['Warmest', numbered(joint)],
      ...(blind(app.view) && typeof heat === 'number' ? [['Last reading', `${Math.round(heat)} C`] as [string, string]] : []),
      [joint.direct ? 'Arm rests at' : 'Walking stops at', `${t[0]} C`],
      ['Lies down at', `${t[1]} C`],
      ['Updated', ago((state?.now ?? 0) - (state?.health_taken[i] ?? 0) + live.silence)],
    ],
    to,
    name: 'Servos',
  }; // prettier-ignore
}
function useAbout(topic: Topic): About {
  const app = useApp();
  const { view, state, info, recorder, live } = app;
  const near = useNearest();
  const computer = app.computer();
  const sensors = { to: '/sensors', name: 'Sensors' };
  switch (topic) {
    case 'state': {
      const word = stateWords(view)[1];
      const text = state?.status !== 'stopped' ? (STATES[word] ?? 'The robot is moving. STOP halts it.') : isDown(state) ? "Motors are off. The robot can't stand up until you clear the stop."
        : "Motors are on. The robot can't move until you clear the stop. It lies down automatically if a motor overheats or the battery runs low."; // prettier-ignore
      return {
        title: 'State',
        value: word,
        text,
        facts: [
          ['Robot', info.name],
          ['In control', other(view)?.name ?? (state?.holder ? nameOf(state.holder) : 'Nobody')],
        ],
        to: '/settings/maintenance',
        name: 'System check',
      };
    }
    case 'signal': {
      const { word, limitedBy } = signalNow(app);
      const strength = app.strength();
      const on = view.link === 'on';
      return {
        title: 'Signal',
        value: word,
        facts: [
          ['Wi-Fi strength', on && strength !== undefined ? `${strength} dBm` : undefined],
          ['Latency', on ? `${view.delay} ms` : undefined],
          ...(limitedBy ? [['Limited by', limitedBy] as [string, string]] : []),
          ['Network', computer?.network?.name],
          ...(on ? [] : [['Last contact', ago(live.silence)] as [string, string]]),
        ],
      };
    }
    case 'video':
      return {
        title: 'Video',
        value: clock(recorder.seconds() ?? 0),
        text: (
          <>
            <p>Recording on the robot. It continues if you close this tab.</p>
            <EndVideo done={() => app.pop(null)} />
          </>
        ),
        to: '/media',
        name: 'Media',
      };
    case 'servo':
    case 'legs': {
      const top = warmest(app, topic === 'legs' ? servosOf(app) : undefined);
      const title = topic === 'legs' ? servosName(app) : 'Warmest servo';
      return top ? aboutServo(app, title, top) : { title, value: NONE };
    }
    case 'limb':
      return { title: 'Arm', value: limbText(app), to: `/servos/${limbOf(app)[0]?.joint.name ?? ''}`, name: 'Servos' };
    case 'camera':
      return {
        title: 'Camera',
        value: cameraText(app),
        text: 'The camera runs only while its video is shown or recorded.',
        to: '/camera',
      };
    case 'lidar': {
      const dark = scannerOf(info)?.blind?.length ? 'stairs, low objects or its blind spot' : 'stairs or low objects';
      return {
        title: 'Lidar',
        value: near.text,
        text: `Nearest object the lidar sees. It can't see ${dark}.`,
        facts: [['Last scan', near.age === undefined ? 'None yet' : ago(near.age)]],
        to: '/lidar',
      };
    }
    case 'tilt':
      return {
        title: 'Tilt',
        value: state?.tilt ? tiltWords(state.tilt) : NONE,
        facts: [['Robot stops past', `${deg(info.max_tilt)} deg`]],
        ...sensors,
      };
    case 'battery': {
      const limits = info.battery;
      const charge = state?.battery.charge;
      const volts = state?.battery.judged ?? state?.battery.voltage;
      return {
        title: 'Battery',
        value: batteryText(app, true),
        facts: [
          ...(blind(view) && charge !== undefined ? [['Last reading', `${charge}%`] as [string, string]] : []),
          ['Voltage, 10 s average', volts === undefined ? undefined : `${volts.toFixed(1)} V`],
          ...(limits
            ? ([
                ...(limits.warning === undefined ? [] : [['Warns below', `${limits.warning}%`]]),
                ['Walking stops at', `${limits.refuse_walk.toFixed(1)} V`],
                ['Lies down at, 0%', `${limits.lie_down.toFixed(1)} V`],
              ] as [string, string][])
            : []),
          ['Updated', ago((state?.now ?? 0) - (state?.battery.taken ?? 0) + live.silence)],
        ],
        ...sensors,
      };
    }
    case 'computer': {
      if (!computer) return { title: 'Computer', value: NONE };
      const { temperature, title, storage, memory } = computer;
      return {
        title: 'Computer',
        value: temperature === undefined ? title : `${Math.round(temperature)} C`,
        limit: COMPUTER_LIMIT,
        facts: [
          ['Model', title],
          ['Storage free', `${(storage[0] / 1e9).toFixed(1)} GB`],
          ['Memory used', `${Math.round(100 * (1 - memory[0] / Math.max(1, memory[1])))}%`],
        ],
        to: '/computer',
      };
    }
    case 'speed':
      return { title: 'Speed', value: speedText(app), text: 'Commanded speed, not measured.' };
  }
}
