// Media, Faults and Log: a list, and the chosen entry beside it.
import { type ReactNode, useEffect, useMemo, useState } from 'react';
import { deletePicture, listPictures, type Picture, renamePicture } from '../robot/pictures.ts';
import type { Entry } from '../robot/words.ts';
import { useApp } from '../ui/app.ts';
import { Button, Mark, Open, Seg } from '../ui/buttons.tsx';
import { Sign } from '../ui/signs.tsx';
import { timeText } from './home.tsx';

function ListDetail({
  tools,
  filter,
  none,
  rows,
  detail,
}: {
  tools?: ReactNode;
  filter?: ReactNode;
  none: string;
  rows: { key: string; inner: ReactNode; on: boolean; pick: () => void }[];
  detail: ReactNode;
}) {
  return (
    <div className="split">
      {tools && <div className="tools">{tools}</div>}
      <section className="list">
        {filter && <div className="filter">{filter}</div>}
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
const Facts = ({ list }: { list: [string, string | undefined][] }) => (
  <dl className="facts2">
    {list.flatMap(([name, value]) =>
      value ? [<dt key={name}>{name}</dt>, <dd key={`${name} value`}>{value}</dd>] : [],
    )}
  </dl>
);

// ---------------------------------------------------------------- pictures

export function Media() {
  const { live, confirm, info } = useApp();
  const [list, setList] = useState<Picture[]>();
  const [chosen, setChosen] = useState<number>();
  const [naming, setNaming] = useState<string>();
  const load = () => void listPictures().then(setList, () => setList([]));
  useEffect(load, []);
  const one = list?.find((p) => p.id === chosen) ?? list?.[0];
  const jpeg = one?.jpeg;
  const url = useMemo(() => jpeg && URL.createObjectURL(jpeg), [jpeg]);
  useEffect(() => () => {
    if (url) URL.revokeObjectURL(url);
  }, [url]); // prettier-ignore
  const save = (picture: Picture, name: string) => {
    setNaming(undefined);
    if (name.trim()) void renamePicture(picture, name.trim().slice(0, 80)).then(load);
  };
  const file =
    one &&
    `${one.name.replace(/[^\w -]/g, '')} ${new Date(one.at).toISOString().slice(0, 19).replaceAll(':', '-')}.jpg`;
  return (
    <ListDetail
      none={list ? 'Nothing saved yet' : 'Loading...'}
      tools={info.sensors.some((s) => s.kinds.includes('color')) && <><Open to="/camera" look="main">Take picture</Open><span className="end soft">Pictures are kept in this browser</span></>}
      rows={(list ?? []).map((p) => ({
        key: String(p.id),
        on: p === one,
        pick: () => {
          setChosen(p.id);
          setNaming(undefined);
        },
        inner: (
          <>
            <span>{p.name}</span>
            <time>{timeText(p.at)}</time>
          </>
        ),
      }))}
      detail={
        one && (
          <>
            {naming === undefined ? (
              <h1>{one.name}</h1>
            ) : (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  save(one, naming);
                }}
              >
                <label>
                  Name
                  <input value={naming} autoFocus maxLength={80} onChange={(e) => setNaming(e.target.value)} />
                </label>
                <div className="two">
                  <Button submit look="main">
                    Save
                  </Button>
                  <Button act={() => setNaming(undefined)}>Cancel</Button>
                </div>
              </form>
            )}
            <Facts list={[['Time', timeText(one.at)], ['Size', `${(one.jpeg.size / 1e6).toFixed(2)} MB`], ['Kind', 'Color']]} />
            <div className="shot">{url && <img src={url} alt={`Taken at ${timeText(one.at)}`} />}</div>
            <div className="two">
              {url && (
                <a className="b main" href={url} download={file}>
                  <b>Download</b>
                </a>
              )}
              {naming === undefined && <Button act={() => setNaming(one.name)}>Rename</Button>}
              <Button look="danger" act={(el) =>
                  confirm(el, { title: `Delete ${one.name}?`, text: "It can't be brought back.", yes: 'Delete', red: true }, () =>
                    void deletePicture(one.id).then(() => {
                      load();
                      live.note('Deleted');
                    }),
                  )
                }>
                Delete...
              </Button>
            </div>
          </>
        )
      }
    />
  ); // prettier-ignore
}

// ---------------------------------------------------------------- faults

export function Faults() {
  const { history, faultList } = useApp();
  const [filter, setFilter] = useState<'now' | 'all'>('now');
  const [chosen, setChosen] = useState<string>();
  const key = (f: { key: string; since: number }) => `${f.key} ${f.since}`;
  const active = history.active.filter((a) => faultList.some((f) => f.key === a.key));
  const list = filter === 'now' ? active : [...active, ...history.ended];
  const one = list.find((f) => key(f) === chosen) ?? list[0];
  const when = (f: (typeof list)[number]) =>
    f.until === undefined ? `Since ${timeText(f.since)}` : `${timeText(f.since)} to ${timeText(f.until)}`;
  return (
    <ListDetail
      none={filter === 'now' ? 'No active faults' : 'No faults since this page opened'}
      tools={
        <Seg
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
        pick: () => setChosen(key(f)),
        inner: (
          <>
            <Sign name={f.level} />
            <span>{f.title}</span>
            <time>{when(f)}</time>
          </>
        ),
      }))}
      detail={
        one && (
          <>
            <Mark level={one.level} />
            <h1>{one.title}</h1>
            {one.more && <p>{one.more}</p>}
            {one.times > 2 && <p>It came {one.times} times. Turn off the robot and check the part.</p>}
            <Facts list={[['Time', when(one)], ...one.facts, ['Times seen', String(one.times)]]} />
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
      tools={
        <>
          <Seg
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
              {e.text}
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
            <h1>{one.text}</h1>
            {one.more && <p>{one.more}</p>}
            <Facts
              list={[
                ['Time', exact(one.at)],
                ['Result', one.result],
                ['From', one.from || 'This computer'],
              ]}
            />
          </>
        )
      }
    />
  );
}
