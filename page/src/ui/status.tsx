// The strip across the top of every screen: what the robot does, and the few values that are told everywhere.
import { type ReactNode, useLayoutEffect, useRef } from 'react';
import { clock } from '../robot/media.ts';
import { blind, lost, other, stateWords } from '../robot/words.ts';
import { useApp } from './app.ts';
import { Sign } from './signs.tsx';
import { temps } from './temp.tsx';
import { batteryText, heatText, signalNow, type Topic, useExplain, warmest } from './values.tsx';

const BatteryMark = ({ charge = 0 }: { charge: number | undefined }) => (
  <svg className="sign wide" viewBox="0 0 26 16" aria-hidden="true">
    <rect x="1" y="3" width="21" height="10" rx="1.6" fill="none" stroke="currentColor" strokeWidth="1.6" />
    <path d="M24 6.2v3.6" stroke="currentColor" strokeWidth="2.2" />
    <rect x="3" y="5" width={(17 * charge) / 100} height="6" fill="currentColor" />
  </svg>
);
const SignalMark = ({ level }: { level: number }) => (
  <svg className="sign" viewBox="0 0 16 16" aria-hidden="true">
    {[1, 2, 3, 4].map((n) => (
      <rect key={n} x={4 * n - 3.5} y={15 - 3.5 * n} width="3" height={3.5 * n} fill="currentColor" opacity={level < n ? 0.3 : 1} />
    ))}
    {level === 0 && <path d="M1 15L15 1" stroke="currentColor" strokeWidth="1.8" />}
  </svg>
); // prettier-ignore
const ServoMark = () => (
  <svg className="sign" viewBox="0 0 24 24" aria-hidden="true">
    <path d="M4 9h16v11H4zM1.5 12H4v3H1.5zM20 12h2.5v3H20zM12 2.5a3.2 3.2 0 1 1 0 6.4 3.2 3.2 0 0 1 0-6.4z" fill="currentColor" />
  </svg>
); // prettier-ignore

/** What stands here as it is now; an old reading or none is a dash, and a press tells the last one. */
const fresh = (text: string) => (/^-?[\d.]+ ?[%CV]$/.test(text) ? text : '-');

export function Bar({ menu }: { menu: ReactNode }) {
  const app = useApp();
  const { view, info, state, faultList, recorder, go, live } = app;
  const ask = useExplain();
  const bar = useRef<HTMLElement>(null);
  const [sign, words] = stateWords(view);
  const dark = blind(view);
  const filmed = dark ? undefined : recorder.now();
  const level = dark ? undefined : faultList[0]?.level;
  const marks = ['', 'marked', 'marked marked2'][Number(filmed !== undefined) + Number(level !== undefined)] ?? '';
  // The name leaves when there is no room for it, and the state may then take two lines.
  useLayoutEffect(() => {
    const el = bar.current;
    if (!el) return;
    el.className = `bar ${marks}`;
    if (el.scrollWidth > el.clientWidth) el.classList.add('tight');
  });
  const item = (topic: Topic, look: string, inner: ReactNode, label?: string) => (
    <button type="button" className={`item ${look}`} aria-label={label} onClick={(e) => ask(topic, e.currentTarget)}>
      {inner}
    </button>
  );
  const by = other(view);
  const who = lost(view) ? `Last contact ${live.silence} s ago` : !dark && by ? `${by.name} in control` : info.name;
  const top = warmest(app);
  // the count of faults says it already
  const told = !dark && faultList.some((f) => top && f.parts.includes(top.joint.name));
  const heat = top ? fresh(heatText(app, top.i)) : '-';
  const battery = fresh(batteryText(app));
  const signal = signalNow(app);
  return (
    <header className="bar" aria-label="Status" ref={bar}>
      {menu}
      {item('state', 'st', <><i className={`dot ${/ring|offline|question|plug/.test(sign) ? 'off' : ''}`} /><strong>{words}</strong><small>{who}</small></>)}
      <span className="grow" />
      {filmed !== undefined && item('video', 'vd', <><i className="reddot" /><span>{clock(filmed.seconds)}</span></>, `Recording ${filmed.what}, ${clock(filmed.seconds)}`)}
      {level && (
        <button type="button" className={`item fl ${level}`} onClick={() => go('/logs/active')}
          aria-label={`${faultList.length} active ${faultList.length === 1 ? 'fault' : 'faults'}`}>
          <b><Sign name={level} />{faultList.length}</b>
        </button>
      )}
      {top?.joint.temperature && !told &&
        item('servo', 'ht', <><ServoMark /><span className="w">Servo</span><span>{temps(heat, top.joint.temperature[1])}</span></>, `Warmest servo ${heat === '-' ? 'not known' : heat}`)}
      {item('signal', 'sg', <><SignalMark level={signal.level} />{signal.level > 0 && signal.level < 4 && <span>{signal.word}</span>}</>, `Signal: ${signal.word}, ${view.delay} ms`)}
      {info.battery &&
        item('battery', 'bt', <><BatteryMark charge={battery === '-' ? undefined : state?.battery.charge} /><span>{battery}</span></>, `Battery ${battery === '-' ? 'not known' : battery}`)}
    </header>
  ); // prettier-ignore
}
