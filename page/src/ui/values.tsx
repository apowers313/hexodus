// The values of the strip, and what a click on a value explains: what it is, what it is made from, how old it is.
import type { ReactNode } from 'react';
import { clock } from '../robot/media.ts';
import { signalOf } from '../robot/live.ts';
import { blind, bodyUnknown, other, stateWords, isDown, nameOf, numbered } from '../robot/words.ts';
import { type App, useApp } from './app.ts';
import { Facts } from './table.tsx';
import { EndVideo, EVERYTHING } from './video.tsx';
import { LIMITS, temps } from './temp.tsx';

export type Topic = 'state' | 'signal' | 'video' | 'servo' | 'battery';

export const NONE = 'No data';
/** A value with its age: plain while fresh, with its age when older than three periods, gone after ten. */
export function aged(text: string | undefined, age: number | undefined, period: number): string {
  if (text === undefined || age === undefined || age < -0.5 || age > 10 * period) return NONE;
  return age > 3 * period ? `${text}, ${Math.round(age)} s ago` : text;
}
const ago = (seconds: number) => `${Math.max(1, Math.round(seconds))} s ago`;

export const servosOf = (app: App) => app.info.joints.flatMap((joint, i) => (joint.direct ? [] : [{ joint, i }]));
export const limbOf = (app: App) => app.info.joints.flatMap((joint, i) => (joint.direct ? [{ joint, i }] : []));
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
const BODY: Topic[] = ['servo', 'battery'];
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
  const to = `/robot/${joint.name}`;
  if (!t) return { title, value: String(servosOf(app).length), text: 'These servos report no temperature.', to, name: 'Robot' }; // prettier-ignore
  return {
    title,
    value: heatText(app, i),
    limit: t[1],
    facts: [
      ['Warmest', numbered(joint)],
      ...(blind(app.view) && typeof heat === 'number' ? [['Last reading', `${Math.round(heat)} C`] as [string, string]] : []),
      [LIMITS[0], `${t[0]} C`],
      [LIMITS[1], `${t[1]} C`],
      ['Updated', ago((state?.now ?? 0) - (state?.health_taken[i] ?? 0) + live.silence)],
    ],
    to,
    name: 'Robot',
  }; // prettier-ignore
}
function useAbout(topic: Topic): About {
  const app = useApp();
  const { view, state, info, recorder, live } = app;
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
    case 'video': {
      const now = recorder.now();
      return {
        title: now?.what === 'everything' ? 'Recording of everything' : 'Video',
        value: clock(now?.seconds ?? 0),
        text: (
          <>
            {now?.what === 'everything' && <p>{EVERYTHING}</p>}
            <p>Recording on the robot. It continues if you close this tab.</p>
            <EndVideo everything={now?.what === 'everything'} done={() => app.pop(null)} />
          </>
        ),
        to: '/media',
        name: 'Media',
      };
    }
    case 'servo': {
      const [title, top] = ['Warmest servo', warmest(app)];
      return top ? aboutServo(app, title, top) : { title, value: NONE };
    }
    case 'battery': {
      const limits = info.battery;
      const charge = state?.battery.charge;
      const volts = state?.battery.judged ?? state?.battery.voltage;
      return {
        title: 'Battery',
        value: batteryText(app, true),
        facts: [
          ...(blind(view) && charge !== undefined ? [['Last reading', `${charge}%`] as [string, string]] : []),
          ['Average voltage', volts === undefined ? undefined : `${volts.toFixed(1)} V`],
          ...(limits
            ? ([
                ...(limits.warning === undefined ? [] : [['Warning level', `${limits.warning}%`]]),
                [LIMITS[0], `${limits.refuse_walk.toFixed(1)} V`],
                ['Lies down', `${limits.lie_down.toFixed(1)} V`],
              ] as [string, string][])
            : []),
          ['Updated', ago((state?.now ?? 0) - (state?.battery.taken ?? 0) + live.silence)],
        ],
        ...sensors,
      };
    }
  }
}
