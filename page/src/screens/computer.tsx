// The robot's computer: a few meters for everybody, and below them all that helps to find a fault.
import { useEffect, useState } from 'react';
import type { Meters } from '../contract/http.ts';
import { api } from '../robot/api.ts';
import { type Meter, mainMeters, moreMeters } from '../robot/meters.ts';
import { SCAN } from '../robot/sensors.ts';
import { blind } from '../robot/words.ts';
import { useApp, useFeed } from '../ui/app.ts';
import { Mark } from '../ui/buttons.tsx';
import { colorOf, COMPUTER_LIMIT, TempLine, temps } from '../ui/temp.tsx';
import { scannerOf } from '../ui/pictures.tsx';
import { said } from './settings.tsx';
import './computer.css';

const EVERY = 2; // seconds
const LONG = 300;
const GAP = 12; // seconds: over a longer hole no line is drawn

/** Measured only while this screen is in front. */
function useMeters(): [Meters | undefined, string] {
  const { history, info } = useApp();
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
            for (const { key, track } of [...mainMeters(m), ...moreMeters(m, info).flatMap((g) => g.meters)])
              if (track !== undefined) history.readMeter(key, m.now, track);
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
  }, [history, info]);
  return [now, wrong];
}

function Bar({ meter: { share = 0, heat, limit = COMPUTER_LIMIT } }: { meter: Meter }) {
  return (
    <svg className="bar100" viewBox="0 0 100 8" preserveAspectRatio="none" aria-hidden="true">
      <rect className="all" width="100" height="8" />
      <rect
        className="now"
        width={Math.max(0, Math.min(100, share * 100))}
        height="8"
        style={heat === undefined ? undefined : { fill: colorOf(heat, limit) }}
      />
    </svg>
  );
}
/** The last minutes. The newest value stands beside it as a number. */
function Trend({ meter, now }: { meter: Meter; now: number }) {
  const list = useApp().history.meters.get(meter.key) ?? [];
  if (meter.track === undefined) return null;
  const values = list.map(([, v]) => v);
  const [low, high] = [meter.most === undefined ? Math.min(...values) : 0, meter.most ?? Math.max(...values)];
  const height = (v: number) => (high > low ? 22 - (20 * (v - low)) / (high - low) : 12);
  const y = (v: number) => height(Math.min(v, high));
  const d = list.map(([t, v], i) => {
    const hole = t - (list[i - 1]?.[0] ?? -Infinity) > GAP;
    return `${hole ? 'M' : 'L'}${(100 - (100 * (now - t)) / LONG).toFixed(1)} ${y(v).toFixed(1)}`;
  });
  return (
    <svg className="trend" viewBox="0 0 100 24" preserveAspectRatio="none" aria-hidden="true">
      {meter.heat === undefined ? (
        <path d={d.join('')} />
      ) : (
        <TempLine id="trend" d={d.join('')} y={height} limit={meter.limit ?? COMPUTER_LIMIT} />
      )}
    </svg>
  );
}
function Explain({ meter }: { meter: Meter }) {
  const list = useApp().history.meters.get(meter.key) ?? [];
  const [first, last] = [list[0], list.at(-1)];
  const minutes = first && last ? Math.round((last[0] - first[0]) / 60) : 0;
  return (
    <>
      <h2>
        {meter.name}
        <b>{temps(meter.value, meter.limit ?? COMPUTER_LIMIT)}</b>
      </h2>
      {meter.odd && (
        <p className="odd">
          <Mark level="caution" word={false} />
          {meter.odd}
        </p>
      )}
      <p>{temps(meter.what, meter.limit ?? COMPUTER_LIMIT)}</p>
      <p>
        <b>Normal:</b> {temps(meter.normal, meter.limit ?? COMPUTER_LIMIT)}
      </p>
      <p className="how">
        {meter.from}
        {meter.track !== undefined && ` The line shows the last ${minutes > 1 ? `${minutes} minutes` : 'minutes'}, as long as this page was open.${meter.most === undefined ? ' Its height runs from the lowest to the highest value of that time, so small changes look large.' : ''}`}
      </p>
    </>
  ); // prettier-ignore
}
function MeterButton({ meter, now, large }: { meter: Meter; now: number; large?: boolean }) {
  const { pop } = useApp();
  return (
    <button
      type="button"
      className={large ? 'meter' : 'line meterline'}
      aria-label={`${meter.name}: ${meter.value}.${meter.odd ? ` ${meter.odd}.` : ''} What this means.`}
      onClick={(e) =>
        pop({ near: e.currentTarget, ask: false, label: meter.name, body: <Explain meter={meter} /> })
      }
    >
      <span>{meter.name}</span>
      {meter.odd && (
        <em className="odd">
          <Mark level="caution" word={false} />
          {meter.odd}
        </em>
      )}
      <Trend meter={meter} now={now} />
      {!large && meter.share !== undefined && <Bar meter={meter} />}
      <b>{temps(meter.value, meter.limit ?? COMPUTER_LIMIT)}</b>
      {large && meter.share !== undefined && <Bar meter={meter} />}
    </button>
  ); // prettier-ignore
}

export function ComputerScreen() {
  const { info, view, computer } = useApp();
  const [meters, wrong] = useMeters();
  const [more, setMore] = useState(false);
  // the lidar runs anyway, and one scan a second costs little; the camera is not started for its meter
  useFeed(more ? scannerOf(info)?.name : undefined, SCAN, 1000);
  if (!meters || blind(view)) return <p className="noscan">{blind(view) ? 'No data' : wrong || 'Measuring...'}</p>;
  return (
    <div className="computer">
      <div>
        <h1>Computer</h1>
        <p className="soft">{computer()?.title}</p>
      </div>
      {wrong && <p role="alert">{wrong}</p>}
      <div className="meters">
        {mainMeters(meters).map((m) => (
          <MeterButton key={m.key} meter={m} now={meters.now} large />
        ))}
      </div>
      <details open={more} onToggle={(e) => setMore(e.currentTarget.open)}>
        <summary>More, for finding a fault</summary>
        <div className="groups">
          {more &&
            moreMeters(meters, info).map((group) => (
              <section className="block" key={group.name}>
                <h2>{group.name}</h2>
                {group.meters.map((m) => (
                  <MeterButton key={m.key} meter={m} now={meters.now} />
                ))}
              </section>
            ))}
        </div>
      </details>
    </div>
  ); // prettier-ignore
}
