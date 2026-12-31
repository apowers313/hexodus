import { useEffect } from 'react';
import type { JointInfo } from '../contract/http.ts';
import { angle, atLimit, measured, poseNow, poseTitle, toPose, turnJoint } from '../robot/moves.ts';
import { bodyUnknown, deg, isDown, upper } from '../robot/words.ts';
import { ready, slow, useApp } from '../ui/app.ts';
import { MotorsOffButton, NextStep } from '../ui/banner.tsx';
import { LimbPicture } from '../ui/body.tsx';
import { Move, Seg } from '../ui/buttons.tsx';
import { cameraOf, CameraTile } from '../ui/pictures.tsx';
import { ServoCard, ServoCell } from '../ui/servo.tsx';
import { limbOf } from '../ui/values.tsx';

export function Limb({ joint: wanted }: { joint: string }) {
  const app = useApp();
  const { info, view, state, live, choices, choose, faultList } = app;
  const go = ready(app, 'joints') && !slow(view);
  const limb = limbOf(app);
  const named = (name: string | undefined) => limb.find((l) => l.joint.name === name);
  const shown = named(wanted) ?? named(faultList.flatMap((f) => f.parts).find(named)) ?? limb[0];
  const now = () => live.get().state;
  const target = view.motion?.kind.startsWith('pose:') ? view.motion.kind.slice(5) : undefined;
  const here = poseNow(info, state);
  useEffect(() => () => live.letGo(), [live]);

  const turn = (joint: JointInfo, way: 1 | -1, text: string, name: string, stop: string) => (
    <Move
      name={name}
      kind={`joint:${joint.name}:${way}`}
      why={atLimit(info, joint.name, way, angle(info, state, joint.name)) ? stop : ''}
      motion={(once) => turnJoint(info, joint.name, way, once, now)}
    >
      {text}
    </Move>
  );
  const opened = (joint: JointInfo) => {
    const [closed, open] = joint.opening ?? [0, 1];
    const at = angle(info, state, joint.name);
    return at === undefined || bodyUnknown(view)
      ? 'No data'
      : `${Math.round((100 * (at - closed)) / (open - closed))}% open`;
  };
  return (
    <div className="cols">
      <div>
        <div className="limbpic">
          {bodyUnknown(view) ? (
            <p className="noscan">No data</p>
          ) : (
            <LimbPicture angles={measured(info, state)} target={target} selected={shown?.joint.name} />
          )}
        </div>
        {go ? (
          <section className="card">
            <div>
              <Seg
                label="How to move"
                now={choices.mode}
                choose={(mode) => choose({ mode })}
                list={[
                  { value: 'press', text: 'Continuous' },
                  { value: 'step', text: 'Step' },
                ]}
              />
            </div>
            {Object.keys(info.poses).length > 0 && (
              <>
                <h3>Poses</h3>
                <div className="pads">
                  {Object.keys(info.poses).map((pose) => (
                    <Move
                      key={pose}
                      name={poseTitle(info, pose)}
                      kind={`pose:${pose}`}
                      why={here === pose && !view.motion ? 'The arm is in this pose' : ''}
                      motion={(once) => toPose(info, pose, once, now)}
                    >
                      {poseTitle(info, pose)}
                    </Move>
                  ))}
                </div>
              </>
            )}
          </section>
        ) : (
          <NextStep drive />
        )}
        {state?.status === 'stopped' && !isDown(state) && (
          <div>
            <MotorsOffButton
              joints={limb.map((l) => l.joint.name)}
              title="Turn off the arm's motors?"
              text="The arm will fall."
            />
          </div>
        )}
        {shown && <ServoCard joint={shown.joint} i={shown.i} />}
      </div>
      <div>
        {cameraOf(info) && (
          <div className="campic">
            <CameraTile />
          </div>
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
                const button = (way: 1 | -1) => {
                  const word = words[way > 0 ? 1 : 0];
                  const stop = joint.opening
                    ? `The gripper is ${way > 0 ? 'open' : 'closed'}`
                    : `At its limit, ${at === undefined ? '?' : deg(at)} deg`;
                  return turn(joint, way, upper(word), `${joint.title}, ${word}`, stop);
                };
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
      </div>
    </div>
  );
}
