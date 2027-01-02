// Logs: what is wrong now, what happened and what the robot's programs wrote, in one list with filters, and the chosen entry
// beside it.
import { type ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import type { LogLine, LogLines } from '../contract/http.ts';
import { api } from '../robot/api.ts';
import type { SeenFault } from '../robot/history.ts';
import { didAndDo, upper, type Entry, type Sign as SignName } from '../robot/words.ts';
import { useApp } from '../ui/app.ts';
import { said } from '../ui/asked.ts';
import { Button, Mark } from '../ui/buttons.tsx';
import { Sign } from '../ui/signs.tsx';
import { Facts } from '../ui/table.tsx';
import { Tabs } from '../ui/tabs.tsx';
import { temps } from '../ui/temp.tsx';
import './logs.css';

const TABS = { active: 'Active faults', faults: 'Faults', stops: 'Stops', movements: 'Movements', all: 'All' } as const;
type Tab = keyof typeof TABS;
type Part = LogLine['part'];
/** What of the robot wrote a line. */
const PARTS: Record<Part, string> = {
  camera: 'Camera', lidar: 'Lidar', walking: 'Walking', safety: 'Safety program', website: 'Website', recorder: 'Recorder',
  wifi: 'Wi-Fi', system: 'System',
}; // prettier-ignore
const isPart = (filter: string | undefined): filter is Part => filter !== undefined && filter in PARTS;
export const FILTERS = ['', ...Object.keys(TABS), ...Object.keys(PARTS)];
/** Of a line of the system check. */
const RESULTS = { ok: 'OK', wrong: 'Failed', not_checked: 'Not checked' } as const;
const AGAIN = 30_000; // every question starts a program on the robot
const KINDS: Record<Exclude<Entry['kind'], 'fault'>, [SignName, string]> = {
  stop: ['dot', 'Stop'],
  move: ['arrow', 'Movement'],
  control: ['info', 'Event'],
};
type Line = { key: string; at: number } & ({ fault: SeenFault } | { entry: Entry } | { wrote: LogLine });

const day = (at: number) =>
  new Date(at).toDateString() === new Date().toDateString()
    ? ''
    : new Date(at).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
const clock = (at: number) => new Date(at).toLocaleTimeString('en-US', { hourCycle: 'h23' });
/** In a row: the day alone for what is older than today. */
const short = (at: number) => day(at) || clock(at);
const full = (at: number) => [day(at), clock(at)].filter(Boolean).join(', ');

/** The lines of one part, or of all; undefined: none are shown. Nobody asks while this page lies behind others. */
function useLines(part: Part | '' | undefined) {
  const [got, setGot] = useState<LogLines & { part: Part | ''; older: boolean }>();
  const [wrong, setWrong] = useState('');
  const reading = got?.part === part && got?.older; // who reads what is older keeps his place
  useEffect(() => {
    if (part === undefined || reading) return;
    let here = true;
    const ask = () => {
      if (document.visibilityState === 'hidden') return;
      api.logLines(part || undefined).then(
        (page) => {
          if (!here) return;
          setGot({ ...page, part, older: false });
          setWrong('');
        },
        (error: unknown) => here && setWrong(said(error)),
      );
    };
    ask();
    const timer = setInterval(ask, AGAIN);
    return () => {
      here = false;
      clearInterval(timer);
    };
  }, [part, reading]);
  const before = got?.before;
  const older = useCallback(() => {
    if (part === undefined || before === undefined) return;
    api.logLines(part || undefined, before).then(
      (page) =>
        setGot((was) =>
          was?.part === part && was.before === before
            ? { lines: [...was.lines, ...page.lines], before: page.before, part, older: true }
            : was,
        ),
      (error: unknown) => setWrong(said(error)),
    );
  }, [part, before]);
  return { got: got?.part === part ? got : undefined, wrong: part === undefined ? '' : wrong, older };
}
/** Lines written at once have one time, and some say the same. */
function wroteOf(lines: LogLine[]): Line[] {
  let nth = 0;
  return lines.map((wrote, i) => {
    nth = lines[i - 1]?.time === wrote.time ? nth + 1 : 0;
    return { key: `${wrote.time} ${nth}`, at: Date.parse(wrote.time), wrote };
  });
}

/** `filter`: from the address. Without one the active faults when there are any, as they were when the screen was opened. */
export function Logs({ filter }: { filter: string }) {
  const { faultList, state, go, history, view, choices, choose } = useApp();
  const [first, setFirst] = useState<Tab>();
  const detail = useRef<HTMLElement>(null);
  const [pressed, press] = useState(0);
  // under the list, on a phone: what was pressed comes into sight
  useEffect(() => { if (pressed) detail.current?.scrollIntoView({ block: 'nearest' }); }, [pressed]); // prettier-ignore
  if (!first && state) setFirst(faultList.length ? 'active' : 'all');
  const now = (filter || first) as Tab | Part | undefined;
  const part = isPart(now) ? now : '';
  const { got, wrong, older } = useLines(part || (now === 'all' ? '' : undefined));
  if (!now) return null;

  const faults: Line[] = [
    ...history.active.filter((a) => faultList.some((f) => f.key === a.key)),
    ...history.ended,
  ].map((fault) => ({ key: `${fault.key} ${fault.since}`, at: fault.since, fault }));
  const entries = (kind?: Entry['kind']): Line[] =>
    history.log.flatMap((entry) =>
      entry.kind === 'fault' || (kind && entry.kind !== kind) ? [] : [{ key: `${entry.at} ${entry.text}`, at: entry.at, entry }],
    ); // prettier-ignore
  const wrote = wroteOf(got?.lines ?? []);
  // while older lines are left on the robot the list ends with the last that came: what is older has its place among them
  const end = got?.before === undefined ? -Infinity : Date.parse(got.before);
  const list = isPart(now)
    ? wrote
    : {
        active: () => faults.filter((l) => 'fault' in l && l.fault.until === undefined),
        faults: () => faults,
        stops: () => entries('stop'),
        movements: () => entries('move'),
        all: () =>
          [
            ...[...faults, ...entries()].filter((l) => l.at >= end || ('fault' in l && l.fault.until === undefined)),
            ...wrote,
          ].sort((a, b) => b.at - a.at),
      }[now]();
  // an old "Stopped" is not shown while a new Stop is on its way
  const waits = view.stop && !part && now !== 'active' && now !== 'faults';
  const more = got?.before !== undefined && <Button act={older}>Show older</Button>;
  const since = `since ${clock(history.since)}, when this website was opened`;
  const foot = { faults: upper(since), movements: upper(since), all: `Faults and movements: ${since}` }[now as string];
  const asking = (part || now === 'all') && !got && !wrong;
  const one = list.find((l) => l.key === choices.fault || ('fault' in l && l.fault.key === choices.fault)) ?? list[0];

  return (
    <div className="logs">
      <div className="headrow">
        <h1>Logs</h1>
        <Tabs label="Filter" now={now} choose={(to) => go(`/logs/${to}`)}
          list={(Object.keys(TABS) as Tab[]).map((value) => ({ value, text: TABS[value],
            mark: value === 'active' && faultList.length > 0 ? faultList.length : undefined }))} />
        <label className="lbl part">
          Part
          <select value={now in TABS && now !== 'all' ? '' : now} onChange={(e) => go(`/logs/${e.target.value}`)}>
            <option value="" hidden>Choose</option>
            <option value="all">All</option>
            {Object.entries(PARTS).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
          </select>
        </label>
        <a className="b" href="/api/v1/logs" download>
          <Sign name="download" />
          <b>Download logs (7 days)</b>
        </a>
      </div>
      {wrong && <p className="none" role="status">{wrong}</p>}
      {waits ? <p className="none">No data</p> : !one ? !wrong && (
        <div className="none">
          <p>{asking ? 'Loading...' : now === 'active' ? 'No active faults' : 'No entries'}</p>
          {more}
        </div>
      ) : (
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
            {more && <div className="last">{more}</div>}
            {foot && <p className="last">{foot}</p>}
          </section>
          <section className="box chosen" ref={detail} aria-label="Chosen entry">
            {'fault' in one ? <FaultDetail fault={one.fault} /> : 'wrote' in one ? <LineDetail line={one.wrote} /> : <EntryDetail entry={one.entry} />}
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
      : 'wrote' in line
      ? [<em key="" className="lvl"><Sign name="info" />{PARTS[line.wrote.part]}</em>, 'Robot', line.wrote.text, undefined,
          line.wrote.result ? RESULTS[line.wrote.result] : '']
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
function LineDetail({ line: { time, part, text, result } }: { line: LogLine }) {
  return (
    <>
      <h2>{text}</h2>
      <Facts list={[['Time', full(Date.parse(time))], ['Part', PARTS[part]], ...(result ? [['Result', RESULTS[result]] as const] : [])]} />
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
