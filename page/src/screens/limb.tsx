import { useEffect } from 'react';
import type { JointInfo } from '../contract/http.ts';
import { angle, atLimit, measured, poseNow, toPose, turnJoint } from '../robot/moves.ts';
import { bodyUnknown, deg, isDown, readable, upper } from '../robot/words.ts';
import { ready, slow, useApp } from '../ui/app.ts';
import { MotorsOffButton, NextStep } from '../ui/banner.tsx';
import { LimbDrawing } from '../ui/body.tsx';
import { Mark, Move, Seg } from '../ui/buttons.tsx';
import { cameraOf, CameraTile } from '../ui/pictures.tsx';
import { heatText, limbOf } from '../ui/values.tsx';

export function Limb() {
  const app = useApp();
  const { info, view, state, live, choices, choose, faultList } = app;
  const go = ready(app, 'joints') && !slow(view);
  const limb = limbOf(app);
  const grip = limb.find(({ joint }) => joint.opening);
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
            <LimbDrawing angles={measured(info, state)} target={target} />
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
                      name={readable(pose)}
                      kind={`pose:${pose}`}
                      why={here === pose && !view.motion ? 'The limb is in this pose' : ''}
                      motion={(once) => toPose(info, pose, once, now)}
                    >
                      {readable(pose)}
                    </Move>
                  ))}
                </div>
              </>
            )}
            {grip && (
              <>
                <h3>
                  {grip.joint.title}, {opened(grip.joint)}
                </h3>
                <div className="pads">
                  {turn(grip.joint, 1, 'Open', 'Open gripper', 'The gripper is open')}
                  {turn(grip.joint, -1, 'Close', 'Close gripper', 'The gripper is closed')}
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
              title="Turn off the limb's motors?"
              text="The limb will fall."
            />
          </div>
        )}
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
                <th>Temperature</th>
              </tr>
            </thead>
            <tbody>
              {limb.map(({ joint, i }) => {
                const at = angle(info, state, joint.name);
                const words = joint.words ?? ['less', 'more'];
                const own = joint !== grip?.joint; // the gripper has its buttons beside the poses
                // the button for left stands at the left
                const [one, two] = words[1] === 'left' ? ([1, -1] as const) : ([-1, 1] as const);
                const button = (way: 1 | -1) =>
                  own &&
                  turn(joint, way, upper(words[way > 0 ? 1 : 0]), `${joint.title}, ${words[way > 0 ? 1 : 0]}`, stop);
                const stop = `At its limit, ${at === undefined ? '?' : deg(at)} deg`;
                const fault = faultList.find((f) => f.parts.includes(joint.name));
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
                      {heatText(app, i)} {fault && !bodyUnknown(view) && <Mark level={fault.level} />}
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
