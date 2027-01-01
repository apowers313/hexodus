// The two tabs of Logs: a list, and the chosen entry beside it.
import { type ReactNode, useState } from 'react';
import type { Entry } from '../robot/words.ts';
import { useApp } from '../ui/app.ts';
import { Mark, Open } from '../ui/buttons.tsx';
import { Sign } from '../ui/signs.tsx';
import { Facts } from '../ui/table.tsx';
import { Tabs } from '../ui/tabs.tsx';
import { temps } from '../ui/temp.tsx';
import { timeText } from './home.tsx';
import './lists.css';

function ListDetail({
  tools,
  filter,
  none,
  from,
  rows,
  detail,
}: {
  tools?: ReactNode;
  filter?: ReactNode;
  none: string;
  /** from when on the list counts */
  from?: string;
  rows: { key: string; inner: ReactNode; on: boolean; pick: () => void }[];
  detail: ReactNode;
}) {
  return (
    <div className="split">
      {tools && <div className="tools">{tools}</div>}
      <section className="list">
        {filter && <div className="filter">{filter}</div>}
        {rows.length > 0 && from && <p className="soft filter">{from}</p>}
        {rows.length ? (
          <div className="lines">
            {rows.map((r) => (
              <button
                type="button"
                className="line"
                key={r.key}
                aria-current={r.on ? 'true' : undefined}
                onClick={r.pick}
              >
                {r.inner}
              </button>
            ))}
          </div>
        ) : (
          <p className="none">{none}</p>
        )}
      </section>
      {detail && <section className="detail">{detail}</section>}
    </div>
  );
}
const colored = (list: [string, string | undefined][], limit?: number) =>
  list.flatMap(([name, value]) => (value ? [[name, temps(value, limit)] as const] : []));

// ---------------------------------------------------------------- faults

export function Faults() {
  const { history, faultList, choices, choose } = useApp();
  const [filter, setFilter] = useState<'now' | 'all'>('now');
  const key = (f: { key: string; since: number }) => `${f.key} ${f.since}`;
  const active = history.active.filter((a) => faultList.some((f) => f.key === a.key));
  const list = filter === 'now' ? active : [...active, ...history.ended];
  const one = list.find((f) => [f.key, key(f)].includes(choices.fault ?? '')) ?? list[0];
  const when = (f: (typeof list)[number]) =>
    f.until === undefined ? `Since ${timeText(f.since)}` : `${timeText(f.since)} to ${timeText(f.until)}`;
  return (
    <ListDetail
      none={filter === 'now' ? 'No active faults' : 'No faults since this page opened'}
      from={
        filter === 'all'
          ? `Since this page opened at ${timeText(history.since)}. For earlier faults, download the logs under Log.`
          : undefined
      }
      tools={
        <Tabs
          label="Show"
          now={filter}
          choose={setFilter}
          list={[
            { value: 'now', text: 'Active' },
            { value: 'all', text: 'All' },
          ]}
        />
      }
      rows={list.map((f) => ({
        key: key(f),
        on: f === one,
        pick: () => choose({ fault: key(f) }),
        inner: (
          <>
            <Sign name={f.level} />
            <span>{temps(f.title, f.limit)}</span>
            <time>{when(f)}</time>
          </>
        ),
      }))}
      detail={
        one && (
          <>
            <Mark level={one.level} />
            <h2>{temps(one.title, one.limit)}</h2>
            {one.more && <p>{temps(one.more, one.limit)}</p>}
            {one.times > 2 && <p>It came {one.times} times. Turn off the robot and check the part.</p>}
            <Facts list={colored([['Time', when(one)], ...one.facts, ['Times seen', String(one.times)]], one.limit)} />
            <div className="two">
              <Open to={one.link} look="main">
                {one.view}
              </Open>
            </div>
          </>
        )
      }
    />
  );
}

// ---------------------------------------------------------------- log

export function Log() {
  const { history, view } = useApp();
  const [filter, setFilter] = useState<'all' | Entry['kind']>('all');
  const [chosen, setChosen] = useState<Entry>();
  // an old "Stopped" is not shown while a new Stop is on its way
  if (view.stop) return <p className="noscan">No data</p>;
  const list = history.log.filter((e) => filter === 'all' || e.kind === filter);
  const one = chosen && list.includes(chosen) ? chosen : list[0];
  const exact = (at: number) => `${timeText(at)}:${String(new Date(at).getSeconds()).padStart(2, '0')}`;
  return (
    <ListDetail
      none="Nothing happened since this page opened"
      from={`Since this page opened at ${timeText(history.since)}. Before that, only stops are listed. The logs you can download hold the last 7 days.`}
      tools={
        <>
          <Tabs
            label="Show"
            now={filter}
            choose={setFilter}
            list={[
              { value: 'all', text: 'All' },
              { value: 'move', text: 'Movements' },
              { value: 'stop', text: 'Stops' },
              { value: 'fault', text: 'Faults' },
            ]}
          />
          <span className="end">
            <a className="b" href="/api/v1/logs" download>
              <b>Download logs</b>
            </a>
          </span>
        </>
      }
      rows={list.map((e, i) => ({
        key: `${e.at} ${i}`,
        on: e === one,
        pick: () => setChosen(e),
        inner: (
          <>
            <span>
              {temps(e.text, e.limit)}
              {e.kind === 'move' && /^(Assistant|Program|ROS)/.test(e.from)
                ? `, ${e.from.replace(/^[AP]/, (c) => c.toLowerCase())}`
                : ''}
            </span>
            <time>{timeText(e.at)}</time>
          </>
        ),
      }))}
      detail={
        one && (
          <>
            <h2>{temps(one.text, one.limit)}</h2>
            {one.more && <p>{temps(one.more, one.limit)}</p>}
            <Facts
              list={colored([
                ['Time', exact(one.at)],
                ['Result', one.result],
                ['From', one.from || 'This computer'],
              ])}
            />
          </>
        )
      }
    />
  );
}
