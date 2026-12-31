// The legs: every servo with its temperature, one of them in detail, and height and tilt of the body.
import { useEffect, useState } from 'react';
import type { JointInfo } from '../contract/http.ts';
import { type BodyPart, type BodyPose, level, measured, moveBody } from '../robot/moves.ts';
import { place } from '../robot/shape.ts';
import { deg, upper } from '../robot/words.ts';
import { ready, slow, useApp } from '../ui/app.ts';
import { LieButton, NextStep } from '../ui/banner.tsx';
import { BodyPicture } from '../ui/body.tsx';
import { Move } from '../ui/buttons.tsx';
import { ServoCard, ServoCell } from '../ui/servo.tsx';
import { MoveSign } from '../ui/signs.tsx';
import { servosOf, warmest } from '../ui/values.tsx';

/** "Left front knee" on the row "Left front" is "Knee". */
const short = (joint: JointInfo, leg: string) =>
  upper(joint.title.toLowerCase().startsWith(leg.toLowerCase()) ? joint.title.slice(leg.length).trim() : joint.title);

function Body() {
  const app = useApp();
  const { info, shape, state, choices, choose, live } = app;
  const angles = measured(info, state);
  const { height, roll, pitch } = info.pose_limits;
  // before the page has moved the body, its height is how far the feet are below it
  const feet =
    shape && info.legs.length
      ? -Math.min(...[...place(shape, angles).values()].map((p) => p.at[2]))
      : (height?.[0] ?? 0);
  const inside = height ? Math.min(height[1], Math.max(height[0], feet)) : feet;
  const body: BodyPose = choices.body ?? { height: inside, roll: 0, pitch: 0 };
  const tell = (pose: BodyPose) => choose({ body: pose });
  const pad = (part: BodyPart, way: 1 | -1, arrow: 'forward' | 'back' | 'left' | 'right', name: string) => {
    const limits = info.pose_limits[part];
    if (!limits) return null;
    const at = way > 0 ? body[part] >= limits[1] - 1e-4 : body[part] <= limits[0] + 1e-4;
    return (
      <Move
        name={name}
        kind={`body:${part}:${way}`}
        why={at ? 'This is its limit' : ''}
        motion={(once) => moveBody(info, body, part, way, once, tell)}
      >
        <MoveSign way={arrow} />
      </Move>
    );
  };
  const lean = [
    pitch && deg(body.pitch) !== 0 && `${Math.abs(deg(body.pitch))} deg ${body.pitch > 0 ? 'forward' : 'back'}`,
    roll && deg(body.roll) !== 0 && `${Math.abs(deg(body.roll))} deg ${body.roll > 0 ? 'right' : 'left'}`,
  ];
  const leans = lean.filter(Boolean).join(', ');
  useEffect(() => () => live.letGo(), [live]);
  return (
    <section className="card">
      <h2>Body</h2>
      {height && (
        <div className="ctlrow">
          <span>
            Height<b>{Math.round(body.height * 1000)} mm</b>
          </span>
          <div className="pads">
            {pad('height', -1, 'back', 'Lower the body')}
            {pad('height', 1, 'forward', 'Raise the body')}
          </div>
        </div>
      )}
      {(roll ?? pitch) && (
        <div className="ctlrow">
          <span>
            Tilt<b>{leans || 'Level'}</b>
          </span>
          <div className="pads">
            {pad('roll', -1, 'left', 'Tilt left')}
            {pad('pitch', 1, 'forward', 'Tilt forward')}
            {pad('pitch', -1, 'back', 'Tilt back')}
            {pad('roll', 1, 'right', 'Tilt right')}
            <Move
              name="Level the body"
              kind="body:level"
              why={leans ? '' : 'The body is level'}
              motion={() => level(info, body, tell)}
            >
              Level
            </Move>
          </div>
        </div>
      )}
      <div>
        <LieButton />
      </div>
    </section>
  );
}

export function Legs({ joint: wanted }: { joint: string }) {
  const app = useApp();
  const { info, faultList, view } = app;
  const servos = servosOf(app);
  // without a name in the address: one with a fault, or the one that was the warmest when the screen was opened
  const [first, setFirst] = useState<string>();
  if (first === undefined && app.state) setFirst(warmest(app)?.joint.name ?? '');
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
  const canPose = ready(app, 'pose') && !slow(view) && info.actions.includes('pose');
  return (
    <div className="cols">
      <div>
        {info.legs.length > 0 && <BodyPicture selected={one?.joint.name} />}
        {canPose ? (
          <Body />
        ) : ready(app) ? (
          <section className="card">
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
