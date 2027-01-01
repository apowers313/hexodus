// The legs: every servo with its temperature, and one of them in detail.
import { useState } from 'react';
import type { JointInfo } from '../contract/http.ts';
import { upper } from '../robot/words.ts';
import { ready, useApp } from '../ui/app.ts';
import { NextStep, PostureSwitch } from '../ui/banner.tsx';
import { BodyPicture } from '../ui/body.tsx';
import { LinkRow } from '../ui/buttons.tsx';
import { ServoCard, ServoCell } from '../ui/servo.tsx';
import { servosOf, warmest } from '../ui/values.tsx';

/** "Left front knee" on the row "Left front" is "Knee". */
export const short = (joint: Pick<JointInfo, 'title'>, leg: string) =>
  upper(joint.title.toLowerCase().startsWith(leg.toLowerCase()) ? joint.title.slice(leg.length).trim() : joint.title);

export function Legs({ joint: wanted }: { joint: string }) {
  const app = useApp();
  const { info, faultList } = app;
  const servos = servosOf(app);
  // without a name in the address: one with a fault, or the one that was the warmest when the screen was opened
  const [first, setFirst] = useState<string>();
  if (first === undefined && app.state) setFirst(warmest(app, servos)?.joint.name ?? '');
  const named = (name: string | undefined) => servos.find((s) => s.joint.name === name);
  const one = named(wanted) ?? named(faultList.flatMap((f) => f.parts).find(named)) ?? named(first) ?? servos[0];
  const columns = Math.max(0, ...info.legs.map((l) => l.joints.length));
  const hot = info.joints.some((j) => j.temperature);
  const cell = (name: string) => {
    const found = servos.find((s) => s.joint.name === name);
    if (!found) return <td key={name} />;
    return (
      <td key={name}>
        <ServoCell joint={found.joint} i={found.i} selected={one?.joint.name === name} />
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
              <PostureSwitch />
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
                      {leg.joints.map(cell)}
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
                      {cell(joint.name)}
                    </tr>
                  ))}
                </tbody>
              </>
            )}
          </table>
        </div>
        {one && <ServoCard joint={one.joint} i={one.i} />}
      </div>
    </div>
  );
}
