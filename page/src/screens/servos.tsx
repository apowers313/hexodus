// Servos: all of them at once on the robot in three dimensions and in tables, and one of them in detail.
import { useEffect, useRef, useState } from 'react';
import type { JointInfo } from '../contract/http.ts';
import { bodyUnknown, jointOf, linkOf } from '../robot/words.ts';
import { useApp } from '../ui/app.ts';
import { Mark, Seg } from '../ui/buttons.tsx';
import { useControls } from '../ui/groups.tsx';
import { heatsOf, Legend } from '../ui/heat.tsx';
import { ServosModelBox } from '../ui/model-box.tsx';
import { angleOf, levelOf, ServoDetail, short } from '../ui/servo.tsx';
import { LIMITS, TempCell, temps } from '../ui/temp.tsx';
import { heatText, limbOf, servosOf, warmest } from '../ui/values.tsx';
import { useMeters } from './computer.tsx';
import './servos.css';

/** What the tables show, and what stands in their heads. */
const SHOWS = {
  Temperature: 'Temperature (C)',
  Angle: 'Angle (deg)',
  Voltage: 'Voltage (V)',
  Timeouts: 'Timeouts',
} as const;
type Show = keyof typeof SHOWS;
interface One {
  joint: JointInfo;
  i: number;
}

export function Servos({ joint: wanted }: { joint: string }) {
  const app = useApp();
  const { info, state, view, faultList, go } = app;
  const [controls] = useControls();
  const [meters] = useMeters();
  const hot = info.joints.some((j) => j.temperature);
  const [show, setShow] = useState<Show>(hot ? 'Temperature' : 'Angle');
  const detail = useRef<HTMLElement>(null);
  useEffect(() => () => { controls.letGoAll(); }, [controls]); // prettier-ignore

  const all: One[] = info.joints.map((joint, i) => ({ joint, i }));
  const [legs, arm] = [servosOf(app), limbOf(app)];
  const named = (name: string | undefined) => all.find((s) => s.joint.name === name);
  // somebody chose it, or a fault names it: then it is marked on the robot. Without either the facts are those of the one
  // that was the warmest when the screen was opened
  const marked = named(wanted) ?? named(faultList.flatMap((f) => f.parts).find((name) => jointOf(info, name)));
  const [first, setFirst] = useState<string>();
  if (first === undefined && state) setFirst(warmest(app)?.joint.name ?? '');
  const one = marked ?? named(first) ?? all[0];

  const heats = heatsOf(app);
  const dead = bodyUnknown(view);
  const top = warmest(app);
  const over = all.filter(({ joint }) => heats.get(joint.name)?.level).length;
  const text = ({ joint, i }: One): string => {
    const volts = state?.voltage[i];
    const value = {
      Temperature: heats.get(joint.name)?.text,
      Angle: dead ? undefined : angleOf(joint, state?.measured[i]),
      Voltage: dead || typeof volts !== 'number' ? undefined : volts.toFixed(1),
      Timeouts: meters?.lost && (meters.lost[joint.name] ?? 0),
    }[show];
    return String(value ?? '-');
  };
  /** One servo as a cell: a press chooses it. */
  const cell = (servo: One | undefined, key: string) => {
    if (!servo) return <td key={key} />;
    const { joint, i } = servo;
    const unit = { Temperature: ' C', Angle: joint.opening ? '% open' : ' deg', Voltage: ' V', Timeouts: ' timeouts' }[show];
    const value = text(servo);
    const level = levelOf(app, joint, i);
    const button = (
      <button type="button" aria-pressed={joint === one?.joint} onClick={() => go(linkOf(joint.name))}
        aria-label={`${joint.title}, ${value === '?' || value === '-' ? 'no data' : value + unit}`}>
        {level && <Mark level={level.level} word={false} />}
        {value}
      </button>
    );
    const heat = value === '?' ? undefined : state?.temperature[i];
    if (show === 'Temperature')
      return <TempCell key={key} heat={heat ?? undefined} limit={joint.temperature?.[1]}>{button}</TempCell>;
    return <td key={key} className="n">{button}</td>;
  }; // prettier-ignore
  const inLegs = info.legs.flatMap((l) => l.joints);
  const others = legs.filter(({ joint }) => !inLegs.includes(joint.name));
  const columns = info.legs.toSorted((a, b) => b.joints.length - a.joints.length)[0];

  return (
    <div className="servos24">
      <div className="headrow">
        <h1>Servos</h1>
        {hot && top && (
          <p>
            <small>Warmest</small> {top.joint.title} {temps(heatText(app, top.i), top.joint.temperature?.[1])}
          </p>
        )}
        {hot && (
          <p>
            <small>Over limit</small> {dead ? '-' : over}
          </p>
        )}
      </div>
      <div className="sgrid">
        <section className="box robotbox" aria-label="Robot model">
          <ServosModelBox chosen={marked?.joint.name}>
            {marked && (
              <button type="button" className="pickline" onClick={() => {
                  detail.current?.scrollIntoView({ block: 'start' });
                  detail.current?.querySelector('h2')?.focus({ preventScroll: true });
                }}>
                <span>{marked.joint.title}</span>
                {hot && temps(heatText(app, marked.i), marked.joint.temperature?.[1])}
                <i className="chev" />
              </button>
            )}
          </ServosModelBox>
          {hot && <Legend />}
        </section>
        <div className="side24">
          <Seg label="Show" now={show} choose={setShow}
            list={(Object.keys(SHOWS) as Show[]).filter((s) => hot || s !== 'Temperature').map((value) => ({ value, text: value }))} />
          {columns && (
            <section className="box">
              <h2>Legs <small>{SHOWS[show]}</small></h2>
              <table className="t grid" aria-label="Leg servos">
                <thead>
                  <tr>
                    <th scope="col">Leg</th>
                    {columns.joints.map((name) => (
                      <th scope="col" className="n" key={name}>{short({ title: jointOf(info, name)?.title ?? '' }, columns.title)}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {info.legs.map((leg) => (
                    <tr key={leg.name}>
                      <th scope="row">{leg.title}</th>
                      {columns.joints.map((name, k) => cell(named(leg.joints[k]), name))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}
          {others.length > 0 && (
            <section className="box">
              <h2>Servos <small>{SHOWS[show]}</small></h2>
              <table className="t grid" aria-label="Servos">
                <tbody>
                  {others.map((s) => (
                    <tr key={s.joint.name}>
                      <th scope="row">{s.joint.title}</th>
                      {cell(s, s.joint.name)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}
          {arm.length > 0 && (
            <section className="box">
              <h2>Arm <small>{SHOWS[show]}</small></h2>
              <table className="t grid arm" aria-label="Arm servos">
                <thead>
                  <tr>
                    <td />
                    {arm.map(({ joint }) => (
                      <th scope="col" className="n" key={joint.name}>{joint.title}{show === 'Angle' && joint.opening && ', % open'}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <th scope="row">Now</th>
                    {arm.map((s) => cell(s, s.joint.name))}
                  </tr>
                  {show === 'Temperature' && (
                    <tr className="stops">
                      <th scope="row">{LIMITS[0]}</th>
                      {arm.map(({ joint }) => <td className="n" key={joint.name}>{joint.temperature?.[0] ?? '-'}</td>)}
                    </tr>
                  )}
                </tbody>
              </table>
            </section>
          )}
          {one && (
            <section className="box detail24" ref={detail} aria-label="Chosen servo">
              <ServoDetail joint={one.joint} i={one.i} lost={meters?.lost && (meters.lost[one.joint.name] ?? 0)}
                more={info.actions.includes('walk') && (
                  <button type="button" className="way" onClick={() => go('/')}>Arm controls<i className="chev" /></button>
                )} />
            </section>
          )}
        </div>
      </div>
    </div>
  ); // prettier-ignore
}
