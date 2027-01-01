// What the screens of the legs and of the arm show of a servo: a cell in a table, and one servo in detail.
import type { JointInfo } from '../contract/http.ts';
import { bodyUnknown, deg, isDown, linkOf, lower, servoOf } from '../robot/words.ts';
import { type App, useApp } from './app.ts';
import { MotorsOffButton } from './banner.tsx';
import { Mark } from './buttons.tsx';
import { TempLine, temps } from './temp.tsx';
import { aged, HEALTH_PERIOD, heatText } from './values.tsx';
import './servo.css';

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
        <text key={c} x={6} y={y(c) + 4.5}>
          {c}
        </text>
      ))}
      {limits?.map((c) => (
        <text key={c} x={440} y={y(c) + 4.5}>
          {c} C
        </text>
      ))}
      {last && (
        <TempLine
          id="line10"
          y={y}
          limit={limits?.[1]}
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

interface One {
  joint: JointInfo;
  i: number;
}
/** One servo in detail; the same for the legs and the arm. */
export const ServoCard = (one: One) => (
  <section className="card">
    <ServoNow {...one} />
    <ServoMore {...one} />
  </section>
);
/** Its values now. */
export function ServoNow({ joint, i }: One) {
  const app = useApp();
  const { state, view, info, faultList, pop } = app;
  const dead = bodyUnknown(view) || !state;
  const angleText = (v: number | null | undefined) => (typeof v === 'number' ? `${deg(v)} deg` : 'None');
  const volts = state?.voltage[i];
  const heat = joint.temperature;
  const figures: [name: string, value: string, what: string][] = [
    ...(heat ? [['Temperature', heatText(app, i), `The robot does not walk from ${heat[0]} C on. From ${heat[1]} C on it rests until the servo has cooled.`] as [string, string, string]] : []), // prettier-ignore
    [
      'Voltage',
      dead
        ? 'No data'
        : aged(
            typeof volts === 'number' ? `${volts.toFixed(1)} V` : undefined,
            state.now - (state.health_taken[i] ?? 0),
            HEALTH_PERIOD,
          ),
      'The supply, measured in this servo. It sinks a little while many motors work.',
    ],
    [
      'Commanded',
      dead ? 'No data' : angleText(state.commanded[i]),
      'The angle the robot asks for. None while the motor is off.',
    ],
    [
      'Measured',
      dead || typeof state.measured[i] !== 'number' ? 'No data' : angleText(state.measured[i]),
      'The angle the servo reports. It stays behind the commanded one when something presses against it.',
    ],
    [
      'Motor',
      dead || typeof state.holding[i] !== 'boolean' ? 'No data' : state.holding[i] ? 'On' : 'Off',
      'On: the motor holds its angle. Off: the joint moves freely.',
    ],
  ];
  const fault = faultList.find((f) => f.parts.includes(joint.name));
  return (
    <>
      <h2>
        {servoOf(info, joint.name)} {fault && <Mark level={fault.level} />}
      </h2>
      <div className="figs">
        {figures.map(([name, value, what]) => (
          <button
            type="button"
            className="val"
            key={name}
            aria-label={`${name}: ${value}. What this means.`}
            onClick={(e) =>
              pop({
                near: e.currentTarget,
                ask: false,
                label: name,
                body: (
                  <>
                    <h2>
                      {name}
                      <b>{temps(value, heat?.[1])}</b>
                    </h2>
                    <p>{temps(what, heat?.[1])}</p>
                  </>
                ),
              })
            }
          >
            <i>{name}</i>
            <span>{temps(value, heat?.[1])}</span>
          </button>
        ))}
      </div>
    </>
  );
}
/** Its last ten minutes and its limits. */
export function ServoMore({ joint }: One) {
  const app = useApp();
  const { state, view, info } = app;
  const dead = bodyUnknown(view) || !state;
  const leg = info.legs.find((l) => l.joints.includes(joint.name));
  return (
    <>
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
          >
            {"Turn off this leg's motors..."}
          </MotorsOffButton>
        </div>
      )}
    </>
  );
}

/** The number in a circle, as in the drawings. */
export const ServoNumber = ({ joint: { servo } }: { joint: JointInfo }) =>
  servo === undefined ? null : <i className="no">{servo}</i>;

/** The number of a servo and its temperature, or its angle where it tells no temperature. A click shows it in detail. */
export function ServoCell({ joint, i, selected }: { joint: JointInfo; i: number; selected: boolean }) {
  const app = useApp();
  const { info, state, view, faultList, go } = app;
  const fault = bodyUnknown(view) ? undefined : faultList.find((f) => f.parts.includes(joint.name));
  const at = state?.measured[i];
  const value = info.joints.some((j) => j.temperature)
    ? heatText(app, i)
    : typeof at === 'number' && !bodyUnknown(view)
      ? `${deg(at)} deg`
      : 'No data';
  return (
    <button
      type="button"
      className="cell"
      title={servoOf(info, joint.name)}
      aria-label={`${joint.title}${joint.servo === undefined ? '' : `, servo ${joint.servo}`}, ${value}`}
      aria-current={selected ? 'true' : undefined}
      onClick={() => go(linkOf(info, joint.name))}
    >
      <ServoNumber joint={joint} />
      <span>{temps(value, joint.temperature?.[1])}</span>
      {fault && <Mark level={fault.level} word={false} />}
    </button>
  );
}
