// Logs: what is wrong now and what happened, in one list with filters, and the chosen entry beside it.
import { type ReactNode, useEffect, useRef, useState } from 'react';
import type { SeenFault } from '../robot/history.ts';
import { didAndDo, type Entry, type Sign as SignName } from '../robot/words.ts';
import { useApp } from '../ui/app.ts';
import { Mark } from '../ui/buttons.tsx';
import { Sign } from '../ui/signs.tsx';
import { Facts } from '../ui/table.tsx';
import { Tabs } from '../ui/tabs.tsx';
import { temps } from '../ui/temp.tsx';
import './logs.css';

const TABS = { active: 'Active faults', faults: 'Faults', stops: 'Stops', movements: 'Movements', all: 'All' } as const;
type Tab = keyof typeof TABS;
export const FILTERS = ['', ...Object.keys(TABS)];
const KINDS: Record<Exclude<Entry['kind'], 'fault'>, [SignName, string]> = {
  stop: ['dot', 'Stop'],
  move: ['arrow', 'Movement'],
  control: ['info', 'Event'],
};
type Line = { key: string; at: number } & ({ fault: SeenFault } | { entry: Entry });

const day = (at: number) =>
  new Date(at).toDateString() === new Date().toDateString()
    ? ''
    : new Date(at).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
const clock = (at: number) => new Date(at).toLocaleTimeString('en-US', { hourCycle: 'h23' });
/** In a row: the day alone for what is older than today. */
const short = (at: number) => day(at) || clock(at);
const full = (at: number) => [day(at), clock(at)].filter(Boolean).join(', ');

/** `filter`: from the address. Without one the active faults when there are any, as they were when the screen was opened. */
export function Logs({ filter }: { filter: string }) {
  const { faultList, state, go, history, view, choices, choose } = useApp();
  const [first, setFirst] = useState<Tab>();
  const detail = useRef<HTMLElement>(null);
  const [pressed, press] = useState(0);
  // under the list, on a phone: what was pressed comes into sight
  useEffect(() => { if (pressed) detail.current?.scrollIntoView({ block: 'nearest' }); }, [pressed]); // prettier-ignore
  if (!first && state) setFirst(faultList.length ? 'active' : 'all');
  const now = (filter || first) as Tab | undefined;
  if (!now) return null;

  const faults: Line[] = [
    ...history.active.filter((a) => faultList.some((f) => f.key === a.key)),
    ...history.ended,
  ].map((fault) => ({ key: `${fault.key} ${fault.since}`, at: fault.since, fault }));
  const entries = (kind?: Entry['kind']): Line[] =>
    history.log.flatMap((entry) =>
      entry.kind === 'fault' || (kind && entry.kind !== kind) ? [] : [{ key: `${entry.at} ${entry.text}`, at: entry.at, entry }],
    ); // prettier-ignore
  const list = {
    active: () => faults.filter((l) => 'fault' in l && l.fault.until === undefined),
    faults: () => faults,
    stops: () => entries('stop'),
    movements: () => entries('move'),
    all: () => [...faults, ...entries()].sort((a, b) => b.at - a.at),
  }[now]();
  // an old "Stopped" is not shown while a new Stop is on its way
  const waits = view.stop && now !== 'active' && now !== 'faults';
  const one = list.find((l) => l.key === choices.fault || ('fault' in l && l.fault.key === choices.fault)) ?? list[0];

  return (
    <div className="logs">
      <div className="headrow">
        <h1>Logs</h1>
        <Tabs label="Filter" now={now} choose={(to) => go(`/logs/${to}`)}
          list={(Object.keys(TABS) as Tab[]).map((value) => ({ value, text: TABS[value],
            mark: value === 'active' && faultList.length > 0 ? faultList.length : undefined }))} />
        <a className="b" href="/api/v1/logs" download>
          <Sign name="download" />
          <b>Download logs (7 days)</b>
        </a>
      </div>
      {waits ? <p className="none">No data</p> : !one ? <p className="none">{now === 'active' ? 'No active faults' : 'No entries'}</p> : (
        <div className="lgrid">
          <section className="box" aria-label="Entries">
            <div className="lhead" aria-hidden="true">
              <span>Time</span><span>Kind</span><span className="from">From</span><span>Event</span><span>State</span>
            </div>
            {list.map((line) => (
              <button type="button" className="entry" key={line.key} aria-current={line === one ? 'true' : undefined}
                onClick={() => { choose({ fault: line.key }); press(pressed + 1); }}>
                <Row line={line} />
              </button>
            ))}
            {now !== 'active' && <p className="foot">{now === 'faults' ? `Since ${clock(history.since)}, when this website was opened` : 'Older entries: stops only'}</p>}
          </section>
          <section className="box chosen" ref={detail} aria-label="Chosen entry">
            {'fault' in one ? <FaultDetail fault={one.fault} /> : <EntryDetail entry={one.entry} />}
          </section>
        </div>
      )}
    </div>
  ); // prettier-ignore
}

function Row({ line }: { line: Line }) {
  const [kind, from, text, limit, state] =
    'fault' in line
      ? [<Mark key="" level={line.fault.level} />, 'Robot', line.fault.title, line.fault.limit,
          line.fault.until === undefined ? 'Active' : `Until ${short(line.fault.until)}`]
      : [<em key="" className="lvl"><Sign name={KINDS[line.entry.kind as keyof typeof KINDS][0]} />{KINDS[line.entry.kind as keyof typeof KINDS][1]}</em>,
          line.entry.from || 'This browser', line.entry.text, line.entry.limit, line.entry.result === 'Refused' ? 'Refused' : '']; // prettier-ignore
  return (
    <>
      <time>{short(line.at)}</time>
      <span className="kind">{kind}</span>
      <span className="from">{from}</span>
      <span className="what">{temps(text, limit)}</span>
      <span className="st">{state}</span>
    </>
  );
}

const colored = (list: [string, ReactNode][], limit?: number) =>
  list.map(([name, value]) => [name, typeof value === 'string' ? temps(value, limit) : value] as const);

function FaultDetail({ fault: f }: { fault: SeenFault }) {
  const { go } = useApp();
  const [did, todo] = didAndDo(f.more);
  return (
    <>
      <h2>{temps(f.title, f.limit)}</h2>
      {did && <><h3>What the robot did</h3><p>{temps(did, f.limit)}</p></>}
      {(todo || f.times > 2) && (
        <><h3>What to do</h3><p>{temps(todo, f.limit)}{f.times > 2 && ' It came back several times. Turn off the robot and check the part.'}</p></>
      )}
      <Facts list={colored([
        ['Level', f.level === 'warning' ? 'Warning' : 'Caution'],
        f.until === undefined ? ['Active since', full(f.since)] : ['Time', `${full(f.since)} to ${full(f.until)}`],
        ['Occurrences', String(f.times)],
        ...f.facts,
      ], f.limit)} />
      <button type="button" className="way" onClick={() => go(f.link)}>{f.view}<i className="chev" /></button>
    </>
  ); // prettier-ignore
}
function EntryDetail({ entry: e }: { entry: Entry }) {
  return (
    <>
      <h2>{temps(e.text, e.limit)}</h2>
      {e.more && <p>{temps(e.more, e.limit)}</p>}
      <Facts
        list={[['Time', full(e.at)], ['From', e.from || 'This browser'], ...(e.result ? [['Result', e.result] as const] : [])]}
      />
    </>
  ); // prettier-ignore
}
