// The robot's computer, a section of Sensors: four meters for everybody, and the tables that help to find a fault.
import { useEffect, useState } from 'react';
import type { Meters } from '../contract/http.ts';
import { api } from '../robot/api.ts';
// prettier-ignore
import {
  bytes, counters, mainMeters, type Meter, networks, offAt, power, programs, storage, system, zones,
} from '../robot/meters.ts';
import { useApp } from '../ui/app.ts';
import { Mark } from '../ui/buttons.tsx';
import { Sign } from '../ui/signs.tsx';
import { Facts, Table } from '../ui/table.tsx';
import { TempCell, TempLine, temps, TempScale } from '../ui/temp.tsx';
import { said } from '../ui/asked.ts';
import './computer.css';

const EVERY = 2; // seconds
const LONG = 300;
const GAP = 12; // seconds: over a longer hole no line is drawn

/** Measured only while this screen is in front. */
export function useMeters(): [Meters | undefined, string] {
  const { history } = useApp();
  const [now, setNow] = useState<Meters>();
  const [wrong, setWrong] = useState('');
  useEffect(() => {
    let ended = false;
    let asking = false; // over a weak Wi-Fi an answer may take longer than the time to the next question
    const ask = () => {
      if (document.hidden || asking) return;
      asking = true;
      void api
        .meters()
        .then(
          (m) => {
            if (ended) return;
            for (const { key, track } of mainMeters(m)) history.readMeter(key, m.now, track);
            setNow(m);
            setWrong('');
          },
          (error: unknown) => {
            if (!ended) setWrong(said(error));
          },
        )
        .finally(() => (asking = false));
    };
    ask();
    const timer = setInterval(ask, EVERY * 1000);
    return () => {
      ended = true;
      clearInterval(timer);
    };
  }, [history]);
  return [now, wrong];
}

export const Bar = ({ share }: { share: number }) => (
  <i className="bar100" aria-hidden="true">
    <b style={{ width: `${Math.max(0, Math.min(1, share)) * 100}%` }} />
  </i>
);
const HIGH = 34;
/** The last five minutes, with both ends of its scale. */
function Trend({ meter: { key, limits }, now }: { meter: Meter; now: number }) {
  const list = useApp().history.meters.get(key) ?? [];
  const [low, high] = limits ? [limits[1] / 2, limits[1]] : [0, 1];
  const y = (v: number) => HIGH - 2 - ((Math.max(low, Math.min(high, v)) - low) / (high - low)) * (HIGH - 4);
  const d = list
    .map(([t, v], i) => {
      const hole = t - (list[i - 1]?.[0] ?? -Infinity) > GAP;
      return `${hole ? 'M' : 'L'}${(300 - (300 * (now - t)) / LONG).toFixed(1)} ${y(v).toFixed(1)}`;
    })
    .join('');
  return (
    <span className="graph">
      <svg viewBox={`0 0 300 ${HIGH}`} preserveAspectRatio="none" aria-hidden="true">
        <path className="g" d={`M0 ${HIGH - 0.5}H300M0 0.5H300`} />
        {limits?.[0] !== undefined && <path className="lim" d={`M0 ${y(limits[0])}H300`} />}
        {limits ? <TempLine id="trend" d={d} y={y} limit={limits[1]} /> : <path className="now" d={d} />}
      </svg>
      <i style={{ top: 4 }}>{limits ? `${Math.round(high)} C` : '100%'}</i>
      <i style={{ top: `calc(${HIGH / 16}rem - 4px)` }}>{Math.round(low)}</i>
      <small>Last 5 min</small>
    </span>
  ); // prettier-ignore
}
function MeterButton({ meter, now }: { meter: Meter; now: number }) {
  const { pop } = useApp();
  const { name, value, odd, limits, facts, what, track } = meter;
  const about = (
    <>
      <h2>{name}<b>{temps(value, limits?.[1])}</b></h2>
      <Facts list={facts.map(([label, text]) => [label, temps(text, limits?.[1])])} />
      {what && <p>{what}</p>}
    </>
  ); // prettier-ignore
  return (
    <button type="button" className="box meter" aria-label={`${name}: ${value}.${odd ? ` ${odd}.` : ''} Details`}
      onClick={(e) => pop({ near: e.currentTarget, ask: false, label: name, body: about })}>
      <span>{name}</span>
      <b>{temps(value, limits?.[1])}</b>
      <Sign name="info" />
      {odd && <Mark level="caution" word={odd} />}
      {limits ? <TempScale of={name} limits={limits} names={['Slows', 'Off']} at={track} /> : <Bar share={track} />}
      <Trend meter={meter} now={now} />
    </button>
  ); // prettier-ignore
}

/** `m`: none before the first answer has come, or without a connection. */
export function Computer({ m, wrong }: { m: Meters | undefined; wrong: string }) {
  const { computer, go } = useApp();
  const main = m ? mainMeters(m) : [];
  const card = m && storage(m);
  return (
    <section className="computer" id="computer" aria-labelledby="computer-title">
      <div className="headrow">
        <h2 id="computer-title">Computer</h2>
        <small>{computer()?.title}</small>
      </div>
      {wrong && <p role="alert">{wrong}</p>}
      {!m && !wrong && <p className="none">Measuring...</p>}
      {m && (
        <>
          <div className="meters">
            {[main.slice(0, 2), main.slice(2)].filter((pair) => pair.length).map((pair, i) => (
              <div key={i}>{pair.map((one) => <MeterButton key={one.key} meter={one} now={m.now} />)}</div>
            ))}
          </div>
          <div className="boxes">
            <section className="box">
              <h3>CPU</h3>
              <Table label="CPU" keyOf={(r) => String(r.core)} rows={m.cores.map((load, i) => ({ core: i + 1, load: Math.round(load * 100) }))}
                columns={[{ head: 'Core', of: (r) => r.core }, { head: 'Load (%)', number: true, of: (r) => r.load }]} />
            </section>
            {programs(m).length > 0 && (
              <section className="box">
                <h3>Programs</h3>
                <Table label="Programs" keyOf={(r) => r.key} rows={programs(m)} columns={[
                  { head: 'Program', of: (r) => r.name },
                  { head: 'CPU (%)', number: true, of: (r) => r.load },
                  { head: 'Memory (MB)', number: true, of: (r) => r.memory },
                  { head: 'Restarts', number: true, of: (r) => (r.restarts ? <Mark level="caution" word={String(r.restarts)} /> : r.restarts) },
                ]} />
              </section>
            )}
            <section className="box"><h3>System</h3><Facts list={system(m)} /></section>
            {power(m).length > 0 && <section className="box"><h3>Power</h3><Facts list={power(m)} /></section>}
            {zones(m).length > 0 && (
              <section className="box">
                <h3>Temperature by zone</h3>
                <div className="tbl">
                  <table className="t zones" aria-label="Temperature by zone">
                    <thead><tr><th scope="col">Zone</th><th scope="col" className="n">Temperature (C)</th></tr></thead>
                    <tbody>
                      {zones(m).map(({ name, heat }) => <tr key={name}><th scope="row">{name}</th><TempCell heat={heat} limit={offAt(m)} /></tr>)}
                    </tbody>
                  </table>
                </div>
              </section>
            )}
            {m.counters && Object.keys(m.counters).length > 0 && (
              <section className="box">
                <h3>Safety program</h3>
                <Table label="Safety program" keyOf={(r) => r.name} rows={counters(m)}
                  columns={[{ head: 'Counter', of: (r) => r.name }, { head: 'Count', number: true, of: (r) => r.count }]} />
                <button type="button" className="way" onClick={() => go('/servos')}>Timeouts by servo<i className="chev" /></button>
              </section>
            )}
            {networks(m).map(({ name, facts }, _, all) => (
              <section className="box" key={name}><h3>Network{all.length > 1 && ` ${name}`}</h3><Facts list={facts} /></section>
            ))}
            {card && (
              <section className="box">
                <h3>Storage{card.full && <Mark level="caution" word="Almost full" />}</h3>
                <Facts list={[
                  ['Used', <span className="charge" key=""><Bar share={card.share} />{card.text}</span>],
                  ...(m.writing === undefined ? [] : [['Write rate', `${bytes(m.writing)}/s`] as const]),
                ]} />
              </section>
            )}
          </div>
        </>
      )}
    </section>
  ); // prettier-ignore
}
