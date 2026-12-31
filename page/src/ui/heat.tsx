// The robot from above and its arm with every servo in the color of its temperature, and what the colors mean.
import type { JointInfo } from '../contract/http.ts';
import { type App, useApp } from './app.ts';
import { BodyPicture, LimbRow, type Look } from './body.tsx';
import { Mark } from './buttons.tsx';
import { bodyUnknown } from '../robot/words.ts';
import { HEALTH_PERIOD } from './values.tsx';

/** A room; the scale ends where the first servo that may get hottest makes the robot lie down. */
const COLD = 20;
const COLORS = [
  [44, 95, 168],
  [143, 195, 222],
  [251, 243, 176],
  [247, 154, 85],
  [201, 32, 31],
] as const;
const rgb = (color: readonly number[]) => `rgb(${color.map(Math.round).join(' ')})`;
const hottest = (joints: JointInfo[]) => Math.max(COLD + 1, ...joints.map((j) => j.temperature?.[1] ?? 0));
export function colorOf(heat: number, hot: number): string {
  const at = Math.min(1, Math.max(0, (heat - COLD) / (hot - COLD))) * (COLORS.length - 1);
  const k = Math.min(COLORS.length - 2, Math.floor(at));
  const [from, to] = [COLORS[k] ?? COLORS[0], COLORS[k + 1] ?? COLORS[4]];
  return rgb(from.map((v, i) => v + (at - k) * ((to[i] ?? 0) - v)));
}

/** By the name of the joint; a value that is not fresh is none. */
export function heatsOf({ info, state, view }: Pick<App, 'info' | 'state' | 'view'>): Map<string, Look> {
  const hot = hottest(info.joints);
  return new Map(
    info.joints.map((joint, i) => {
      const heat = state?.temperature[i];
      const age = (state?.now ?? 0) - (state?.health_taken[i] ?? 0);
      if (bodyUnknown(view) || typeof heat !== 'number' || age > 3 * HEALTH_PERIOD)
        return [joint.name, { text: '?', spoken: 'no data' }];
      const [warn, stop] = joint.temperature ?? [Infinity, Infinity];
      const level = heat >= stop ? 'warning' : heat >= warn ? 'caution' : undefined;
      const text = String(Math.round(heat));
      return [joint.name, { color: colorOf(heat, hot), text, spoken: `${text} C`, level }];
    }),
  );
}
/** Servos with the same two limits, in the words of the page. */
function groups({ info }: App): { limits: readonly [number, number]; who: string }[] {
  const found = new Map<string, { limits: readonly [number, number]; joints: JointInfo[] }>();
  for (const joint of info.joints) {
    if (!joint.temperature) continue;
    const limits = [joint.temperature[0], joint.temperature[1]] as const;
    const group = found.get(limits.join()) ?? { limits, joints: [] };
    group.joints.push(joint);
    found.set(limits.join(), group);
  }
  return [...found.values()].map(({ limits, joints }) => {
    const legs =
      info.legs.length > 0 && info.legs.every((l) => l.joints.every((n) => joints.some((j) => j.name === n)));
    const others = joints.filter((j) => !legs || !info.legs.some((l) => l.joints.includes(j.name)));
    const all = joints.length === info.joints.length;
    return { limits, who: all ? 'All servos' : [...(legs ? ['Legs'] : []), ...others.map((j) => j.title)].join(', ') };
  });
}
function Legend() {
  const app = useApp();
  const hot = hottest(app.info.joints);
  const list = groups(app);
  const x = (c: number) => 14 + (472 * (c - COLD)) / (hot - COLD);
  const marks = [...new Set(list.flatMap((g) => g.limits))];
  return (
    <div className="heatlegend">
      <svg viewBox="0 0 500 40" role="img" aria-label={`Blue is ${COLD} C or colder, red is ${hot} C or hotter`}>
        <defs>
          <linearGradient id="heat">
            {COLORS.map((c, i) => (
              <stop key={i} offset={i / (COLORS.length - 1)} stopColor={rgb(c)} />
            ))}
          </linearGradient>
        </defs>
        <rect x={14} y={2} width={472} height={14} rx={3} fill="url(#heat)" />
        {marks.map((c) => (
          <path key={c} d={`M${x(c)} 0V20`} />
        ))}
        {[COLD, 40, ...marks].map((c) => (
          <text key={c} x={x(c)} y={35} textAnchor="middle">
            {c} C
          </text>
        ))}
      </svg>
      {list.map(({ limits: [warn, stop], who }) => (
        <p key={who}>
          <b>{who}:</b> <Mark level="caution" word={false} /> from {warn} C the robot does not walk,{' '}
          <Mark level="warning" word={false} /> from {stop} C the robot rests until it has cooled
        </p>
      ))}
      <p className="soft">Degrees Celsius. "?" means no fresh value.</p>
    </div>
  );
}

export function Temperatures() {
  const app = useApp();
  const heats = heatsOf(app);
  return (
    <div className="heat">
      {app.info.legs.length > 0 && <BodyPicture looks={heats} />}
      {app.info.joints.some((j) => j.direct) && (
        <div className="armrow">
          <b>Arm</b>
          <LimbRow looks={heats} />
        </div>
      )}
      <Legend />
    </div>
  );
}
