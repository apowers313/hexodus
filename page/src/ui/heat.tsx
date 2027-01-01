// The robot from above and its arm with every servo in the color of its temperature.
import type { JointInfo } from '../contract/http.ts';
import { type App, useApp } from './app.ts';
import { BodyPicture, LimbRow, type Look } from './body.tsx';
import { Mark } from './buttons.tsx';
import { bodyUnknown, upper } from '../robot/words.ts';
import { colorOf, TempScale } from './temp.tsx';
import { HEALTH_PERIOD } from './values.tsx';

/** By the name of the joint; a value that is not fresh is none. */
export function heatsOf({ info, state, view }: Pick<App, 'info' | 'state' | 'view'>): Map<string, Look> {
  return new Map(
    info.joints.map((joint, i) => {
      const heat = state?.temperature[i];
      const age = (state?.now ?? 0) - (state?.health_taken[i] ?? 0);
      if (bodyUnknown(view) || typeof heat !== 'number' || age > 3 * HEALTH_PERIOD)
        return [joint.name, { text: '?', spoken: 'no data' }];
      const [warn, stop] = joint.temperature ?? [Infinity, Infinity];
      const level = heat >= stop ? 'warning' : heat >= warn ? 'caution' : undefined;
      const text = String(Math.round(heat));
      return [joint.name, { color: colorOf(heat, joint.temperature?.[1]), text, spoken: `${text} C`, level }];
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
    return {
      limits,
      who: all
        ? 'All servos'
        : upper([...(legs ? ['Legs'] : []), ...others.map((j) => j.title)].join(', ').toLowerCase()),
    };
  });
}
/** One scale for each kind of servo. */
export const Legend = () => (
  <div className="heatlegend">
    {groups(useApp()).map(({ limits, who }) => (
      <TempScale key={who} of={who} limits={limits} />
    ))}
    <ul>
      <li>
        <Mark level="caution" word={false} /> Over first limit
      </li>
      <li>
        <Mark level="warning" word={false} /> Over max
      </li>
      <li>
        <i className="hatch" /> No reading
      </li>
    </ul>
  </div>
);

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
