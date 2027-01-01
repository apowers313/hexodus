// One servo in detail: its facts, its last ten minutes, and for a joint of the arm the two buttons that move it.
import type { ReactNode } from 'react';
import type { JointInfo } from '../contract/http.ts';
import { bodyUnknown, deg, lower, upper } from '../robot/words.ts';
import { type App, useApp } from './app.ts';
import { MotorsOffButton } from './banner.tsx';
import { Mark } from './buttons.tsx';
import { Act } from './groups.tsx';
import { Facts } from './table.tsx';
import { TempLine, temps } from './temp.tsx';
import { aged, HEALTH_PERIOD, heatText, limbOf, NONE } from './values.tsx';

/** "Left front knee" on the row "Left front" is "Knee". */
export const short = (joint: Pick<JointInfo, 'title'>, leg: string) =>
  upper(joint.title.toLowerCase().startsWith(leg.toLowerCase()) ? joint.title.slice(leg.length).trim() : joint.title);

/** An angle as people read it: of the gripper, how far it is open. Without its unit for a cell of a table. */
export function angleOf({ opening }: JointInfo, at: number | null | undefined): number | undefined {
  if (typeof at !== 'number') return undefined;
  if (!opening) return deg(at);
  return Math.round((100 * (at - opening[0])) / (opening[1] - opening[0]));
}
const unitOf = ({ opening }: JointInfo) => (opening ? '% open' : ' deg');
/** What the heat of a servo means, or that it has another fault. */
export function levelOf({ faultList, state, view }: App, joint: JointInfo, i: number) {
  const heat = state?.temperature[i];
  const [first, most] = joint.temperature ?? [Infinity, Infinity];
  if (bodyUnknown(view)) return undefined;
  if (typeof heat === 'number' && heat >= first)
    return heat >= most ? ({ level: 'warning', word: 'Too hot' } as const) : ({ level: 'caution', word: 'Warm' } as const); // prettier-ignore
  const fault = faultList.find((f) => f.parts.includes(joint.name));
  return fault && { level: fault.level, word: true };
}

const HIGH = 80;
/** The last ten minutes, with both ends of its scale and both limits. */
function Chart({ joint, limits: [first, most], app }: { joint: JointInfo; limits: [number, number]; app: App }) {
  const points = app.history.heat.get(joint.name) ?? [];
  const now = app.state?.now ?? 0;
  const [low, high] = [20, most + 10];
  const x = (t: number) => 300 * (1 + Math.max(-600, t - now) / 600);
  const y = (c: number) => HIGH - 4 - ((Math.max(low, Math.min(high, c)) - low) / (high - low)) * (HIGH - 8);
  const last = points.at(-1);
  return (
    <div className="graph">
      <svg viewBox={`0 0 300 ${HIGH}`} preserveAspectRatio="none" role="img"
        aria-label={`Temperature in the last 10 minutes${last ? `, now ${Math.round(last[1])} C` : ''}`}>
        <path className="g" d={`M0 ${HIGH - 0.5}H300M0 0.5H300`} />
        <path className="lim" d={`M0 ${y(first)}H300M0 ${y(most)}H300`} />
        {last && (
          <TempLine id="line10" y={y} limit={most}
            d={`M${[...points, [now, last[1]] as const].map(([t, c]) => `${x(t).toFixed(1)} ${y(c).toFixed(1)}`).join('L')}`} />
        )}
      </svg>
      {[high, most, first, low].map((c, k) => (
        <i key={c} style={{ top: y(c) }}>{k ? c : `${c} C`}</i>
      ))}
      <small>Last 10 min</small>
    </div>
  ); // prettier-ignore
}

/** `lost`: how many of its answers did not come, as far as the robot has told. `more`: a way on, beside its buttons. */
export function ServoDetail({ joint, i, lost, more }: { joint: JointInfo; i: number; lost: number | undefined; more: ReactNode }) {
  const app = useApp();
  const { state, view, info } = app;
  const dead = bodyUnknown(view) || !state;
  const heat = joint.temperature;
  const volts = state?.voltage[i];
  const holds = state?.holding[i];
  const leg = info.legs.find((l) => l.joints.includes(joint.name));
  const level = levelOf(app, joint, i);
  const told = (at: number | null | undefined, none: string) => {
    const value = angleOf(joint, at);
    return dead ? NONE : value === undefined ? none : `${value}${unitOf(joint)}`;
  };
  const words = joint.words ?? ['less', 'more'];
  // forward, left and open come first, whichever way the servo counts
  const ways = ['right', 'back', 'close'].includes(words[1]) ? ([-1, 1] as const) : ([1, -1] as const);
  return (
    <>
      <h2 tabIndex={-1}>
        {joint.title} {level && <Mark {...level} />}
      </h2>
      <div className="pair">
        <Facts
          list={[
            ...(heat
              ? ([
                  ['Temperature', temps(heatText(app, i), heat[1])],
                  [joint.direct ? 'Arm stops at' : 'Walking stops at', temps(`${heat[0]} C`, heat[1])],
                  [joint.direct ? 'Max' : 'Lies down at', temps(`${heat[1]} C`, heat[1])],
                ] as const)
              : []),
            ['Voltage', dead || typeof volts !== 'number' ? NONE : aged(`${volts.toFixed(1)} V`, state.now - (state.health_taken[i] ?? 0), HEALTH_PERIOD)],
            ['Timeouts', lost],
          ]}
        />
        <Facts
          list={[
            ['Servo number', joint.servo],
            ['Commanded', told(state?.commanded[i], 'None')],
            ['Measured', told(state?.measured[i], NONE)],
            ['Motor', dead || typeof holds !== 'boolean' ? NONE : holds ? 'On' : 'Off'],
            ['Range', joint.opening ? '0 to 100% open' : `${deg(joint.limits[0])} to ${deg(joint.limits[1])} deg`],
          ]}
        />
      </div>
      {!dead && heat && (
        <div className="graphbox">
          <h3>Temperature (C)</h3>
          <Chart joint={joint} limits={heat} app={app} />
        </div>
      )}
      {(joint.direct || leg) && (
        <div className="movers">
          {joint.direct && ways.map((way) => (
            <Act key={way} id={`joint:${joint.name}:${way}`}>{upper(words[way > 0 ? 1 : 0])}</Act>
          ))}
          {joint.direct && more}
          {leg ? (
            <MotorsOffButton stays joints={leg.joints} title={`Turn off ${lower(leg.title)} leg motors?`} text="The leg goes limp. The robot may drop.">
              {"Turn off this leg's motors..."}
            </MotorsOffButton>
          ) : (
            <MotorsOffButton stays joints={limbOf(app).map((l) => l.joint.name)} title="Turn off arm motors?" text="The arm will fall.">
              Turn off arm motors...
            </MotorsOffButton>
          )}
        </div>
      )}
    </>
  );
} // prettier-ignore
