// The legs: every servo with its temperature, and one of them in detail.
import { useState } from 'react';
import type { JointInfo } from '../contract/http.ts';
import { bodyUnknown, deg, isDown, upper, lower } from '../robot/words.ts';
import { type App, ready, useApp } from '../ui/app.ts';
import { LieButton, MotorsOffButton, NextStep } from '../ui/banner.tsx';
import { BodyPicture } from '../ui/body.tsx';
import { LinkRow, Mark } from '../ui/buttons.tsx';
import { aged, HEALTH_PERIOD, heatText, servosOf, warmest } from '../ui/values.tsx';

/** "Left front knee" on the row "Left front" is "Knee". */
const short = (joint: JointInfo, leg: string) =>
  upper(joint.title.toLowerCase().startsWith(leg.toLowerCase()) ? joint.title.slice(leg.length).trim() : joint.title);

function Chart({ joint, app }: { joint: JointInfo; app: App }) {
  const points = app.history.heat.get(joint.name) ?? [];
  const now = app.state?.now ?? 0;
  const limits = joint.temperature;
  const top = Math.max(60, (limits?.[1] ?? 60) + 6);
  const x = (t: number) => 34 + 400 * (1 + Math.max(-600, t - now) / 600);
  const y = (c: number) => 128 - ((Math.max(16, c) - 20) * 102) / (top - 20);
  const last = points.at(-1);
  return (
    <svg
      className="chart"
      viewBox="0 0 480 152"
      role="img"
      aria-label={`Temperature in the last 10 minutes${last ? `, now ${Math.round(last[1])} C` : ''}`}
    >
      <path className="g" d={[20, 40, 60].map((c) => `M34 ${y(c)}H434`).join('')} />
      {limits && <path className="lim" d={limits.map((c) => `M34 ${y(c)}H434`).join('')} />}
      {[20, 40, 60].map((c) => (
        <text key={c} x={28} y={y(c) + 4} textAnchor="end">
          {c}
        </text>
      ))}
      {limits?.map((c, i) => (
        <text key={c} x={440} y={y(c) + 5 - i}>
          {c} C
        </text>
      ))}
      {last && (
        <path
          className="ln"
          d={`M${[...points, [now, last[1]] as const].map(([t, c]) => `${x(t).toFixed(1)} ${y(c).toFixed(1)}`).join('L')}`}
        />
      )}
      <text x={34} y={148}>
        10 min ago
      </text>
      <text x={434} y={148} textAnchor="end">
        Now
      </text>
    </svg>
  );
}

function Servo({ joint, i }: { joint: JointInfo; i: number }) {
  const app = useApp();
  const { state, view, info, faultList } = app;
  const dead = bodyUnknown(view) || !state;
  const angleText = (v: number | null | undefined) => (typeof v === 'number' ? `${deg(v)} deg` : 'None');
  const volts = state?.voltage[i];
  const figures: [string, string][] = [
    ...(joint.servo === undefined ? [] : [['Servo', String(joint.servo)] as [string, string]]),
    ...(joint.temperature ? [['Temperature', heatText(app, i)] as [string, string]] : []),
    [
      'Voltage',
      dead
        ? 'No data'
        : aged(
            typeof volts === 'number' ? `${volts.toFixed(1)} V` : undefined,
            state.now - (state.health_taken[i] ?? 0),
            HEALTH_PERIOD,
          ),
    ],
    ['Commanded', dead ? 'No data' : angleText(state.commanded[i])],
    ['Measured', dead || typeof state.measured[i] !== 'number' ? 'No data' : angleText(state.measured[i])],
  ];
  const fault = faultList.find((f) => f.parts.includes(joint.name));
  const leg = info.legs.find((l) => l.joints.includes(joint.name));
  return (
    <section className="card">
      <h2>
        {joint.title} {fault && <Mark level={fault.level} />}
      </h2>
      <div className="figs">
        {figures.map(([name, value]) => (
          <div key={name}>
            <span>{name}</span>
            <b>{value}</b>
          </div>
        ))}
      </div>
      {!dead && joint.temperature && <Chart joint={joint} app={app} />}
      <p className="soft">
        Moves between {deg(joint.limits[0])} and {deg(joint.limits[1])} deg.
      </p>
      {leg && !dead && state.status === 'stopped' && !isDown(state) && (
        <div>
          <MotorsOffButton
            joints={leg.joints}
            title={`Turn off the motors of the ${lower(leg.title)} leg?`}
            text="The leg will go limp, and the robot may tip over."
          />
        </div>
      )}
    </section>
  );
}

export function Legs({ joint: wanted }: { joint: string }) {
  const app = useApp();
  const { info, go, faultList, view } = app;
  const servos = servosOf(app);
  // without a name in the address: one with a fault, or the one that was the warmest when the screen was opened
  const [first, setFirst] = useState<string>();
  if (first === undefined && app.state) setFirst(warmest(app)?.joint.name ?? '');
  const named = (name: string | undefined) => servos.find((s) => s.joint.name === name);
  const one = named(wanted) ?? named(faultList.flatMap((f) => f.parts).find(named)) ?? named(first) ?? servos[0];
  const columns = Math.max(0, ...info.legs.map((l) => l.joints.length));
  const hot = info.joints.some((j) => j.temperature);
  const cell = (name: string, title: string) => {
    const found = servos.find((s) => s.joint.name === name);
    if (!found) return <td key={name} />;
    const fault = bodyUnknown(view) ? undefined : faultList.find((f) => f.parts.includes(name));
    const at = app.state?.measured[found.i];
    const heat = hot
      ? heatText(app, found.i)
      : typeof at === 'number' && !bodyUnknown(view)
        ? `${deg(at)} deg`
        : 'No data';
    return (
      <td key={name}>
        <button
          type="button"
          className="cell"
          aria-label={`${title}, ${heat}`}
          aria-current={one?.joint.name === name ? 'true' : undefined}
          onClick={() => go(`/legs/${name}`)}
        >
          {heat}
          {fault && <Mark level={fault.level} word={false} />}
        </button>
      </td>
    );
  };
  return (
    <div className="cols">
      <div>
        {info.legs.length > 0 && <BodyPicture selected={one?.joint.name} />}
        {ready(app) ? (
          <section className="card">
            {info.actions.includes('pose') && (
              <LinkRow label="Move the body" value="Height and tilt are on Drive" to="/drive" />
            )}
            <div>
              <LieButton />
            </div>
          </section>
        ) : (
          <NextStep drive />
        )}
      </div>
      <div>
        <div className="tablebox">
          <table>
            {info.legs.length > 0 ? (
              <>
                <thead>
                  <tr>
                    <th>Leg</th>
                    {Array.from({ length: columns }, (_, k) => {
                      const leg = info.legs[0];
                      const joint = info.joints.find((j) => j.name === leg?.joints[k]);
                      return <th key={k}>{joint && leg ? short(joint, leg.title) : ''}</th>;
                    })}
                  </tr>
                </thead>
                <tbody>
                  {info.legs.map((leg) => (
                    <tr key={leg.name}>
                      <td>{leg.title}</td>
                      {leg.joints.map((name) => cell(name, info.joints.find((j) => j.name === name)?.title ?? name))}
                    </tr>
                  ))}
                </tbody>
              </>
            ) : (
              <>
                <thead>
                  <tr>
                    <th>Servo</th>
                    <th>{hot ? 'Temperature' : 'Angle'}</th>
                  </tr>
                </thead>
                <tbody>
                  {servos.map(({ joint }) => (
                    <tr key={joint.name}>
                      <td>{joint.title}</td>
                      {cell(joint.name, joint.title)}
                    </tr>
                  ))}
                </tbody>
              </>
            )}
          </table>
        </div>
        {one && <Servo joint={one.joint} i={one.i} />}
      </div>
    </div>
  );
}
