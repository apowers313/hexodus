import { useEffect, useState } from 'react';
import type { JointInfo } from '../contract/http.ts';
import { angle } from '../robot/moves.ts';
import { bodyUnknown, deg, isDown, upper } from '../robot/words.ts';
import { ready, slow, useApp } from '../ui/app.ts';
import { MotorsOffButton, NextStep } from '../ui/banner.tsx';
import { Act, ArmGroup, Rows, useControls } from '../ui/groups.tsx';
import { cameraOf, CameraTile } from '../ui/pictures.tsx';
import { ServoCell, ServoMore, ServoNow } from '../ui/servo.tsx';
import { SidePicture } from '../ui/side.tsx';
import { limbOf } from '../ui/values.tsx';

export function Limb({ joint: wanted }: { joint: string }) {
  const app = useApp();
  const { info, view, state, faultList } = app;
  const [controls] = useControls();
  const go = ready(app, 'joints') && !slow(view);
  const limb = limbOf(app);
  const named = (name: string | undefined) => limb.find((l) => l.joint.name === name);
  const shown = named(wanted) ?? named(faultList.flatMap((f) => f.parts).find(named)) ?? limb[0];
  const [pose, setPose] = useState('');
  useEffect(() => () => { controls.letGoAll(); }, [controls]); // prettier-ignore

  const opened = (joint: JointInfo) => {
    const [closed, open] = joint.opening ?? [0, 1];
    const at = angle(info, state, joint.name);
    return at === undefined || bodyUnknown(view)
      ? 'No data'
      : `${Math.round((100 * (at - closed)) / (open - closed))}% open`;
  };
  return (
    <div className="cols limb">
      <div>
        <section className="limbpic pane">
          <h2>Robot from the side</h2>
          <SidePicture point={go ? pose : ''} selected={shown?.joint.name} />
        </section>
        {go ? (
          <div className="armctl dash">
            <ArmGroup point={setPose} />
            <Rows />
          </div>
        ) : (
          <NextStep drive />
        )}
        {state?.status === 'stopped' && !isDown(state) && (
          <div>
            <MotorsOffButton
              joints={limb.map((l) => l.joint.name)}
              title="Turn off the arm's motors?"
              text="The arm will fall."
            >
              Turn off arm motors...
            </MotorsOffButton>
          </div>
        )}
      </div>
      <div>
        {cameraOf(info) && (
          <div className="campic">
            <CameraTile />
          </div>
        )}
        {/* beside the controls, so that the values of a servo are in sight also in a low window */}
        {shown && (
          <section className="card">
            <ServoNow joint={shown.joint} i={shown.i} />
          </section>
        )}
        <div className={`tablebox ${go ? 'limbtable' : ''}`}>
          <table>
            <thead>
              <tr>
                <th>Joint</th>
                {go && <th />}
                <th>Angle</th>
                {go && <th />}
                <th>Servo</th>
              </tr>
            </thead>
            <tbody>
              {limb.map(({ joint, i }) => {
                const at = angle(info, state, joint.name);
                const words = joint.words ?? ['less', 'more'];
                // the button for left stands at the left
                const [one, two] = words[1] === 'left' ? ([1, -1] as const) : ([-1, 1] as const);
                const button = (way: 1 | -1) => (
                  <Act id={`joint:${joint.name}:${way}`}>{upper(words[way > 0 ? 1 : 0])}</Act>
                );
                return (
                  <tr key={joint.name}>
                    <td>{joint.title}</td>
                    {go && <td className="act">{button(one)}</td>}
                    <td>
                      {joint.opening
                        ? opened(joint)
                        : at === undefined || bodyUnknown(view)
                          ? 'No data'
                          : `${deg(at)} deg`}
                    </td>
                    {go && <td className="act">{button(two)}</td>}
                    <td>
                      <ServoCell joint={joint} i={i} selected={joint === shown?.joint} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {shown && (
          <section className="card">
            <ServoMore joint={shown.joint} i={shown.i} />
          </section>
        )}
      </div>
    </div>
  );
}
