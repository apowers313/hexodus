// Everything the robot measures of itself, live.
import type { ReactNode } from 'react';
import { bodyUnknown } from '../robot/words.ts';
import { useApp } from '../ui/app.ts';
import { LinkRow, Open } from '../ui/buttons.tsx';
import { otherSensors } from '../ui/screens.ts';
import { NONE, tiltWords, batteryText, signalNow, type Topic, useExplain } from '../ui/values.tsx';
import './sensors.css';

function Value({
  label,
  topic,
  about,
  children,
}: {
  label: string;
  topic?: Topic;
  about?: string;
  children: ReactNode;
}) {
  const { pop } = useApp();
  const ask = useExplain();
  return (
    <div className="line">
      <span>{label}</span>
      <button
        type="button"
        className="val"
        aria-label={`${label}. What this means.`}
        onClick={(e) => {
          const near = e.currentTarget;
          if (topic) ask(topic, near);
          else pop({ near, ask: false, label: 'Details', body: <><h2>{label}</h2><p>{about}</p></> }); // prettier-ignore
        }}
      >
        <span>{children}</span>
      </button>
    </div>
  );
}
const three = (values: number[], factor: number, unit: string) =>
  `${values.map((v) => (v * factor).toFixed(1)).join(', ')} ${unit}`;

export function Sensors() {
  const app = useApp();
  const { info, state, view } = app;
  const body = bodyUnknown(view) ? undefined : state;
  const motion = body?.imu.at(-1);
  const pad = body?.gamepad;
  return (
    <div className="single stack">
      <section className="job">
        <h2 className="big">Body</h2>
        <div className="lines">
          <Value label="Tilt" topic="tilt">{body?.tilt ? tiltWords(body.tilt) : NONE}</Value>
          <Value label="Turning" about="How fast the body turns: around the axis that points forward, the one that points left, and the one that points up. Measured by the motion sensor on the control board.">
            {motion ? three(motion.slice(1, 4), 180 / Math.PI, 'deg/s') : NONE}
          </Value>
          <Value label="Acceleration" about="What pushes the body forward, left and up. At rest it is 9.8 up: the floor carries the robot against gravity. Measured by the motion sensor on the control board.">
            {motion ? three(motion.slice(4, 7), 1, 'm/s2') : NONE}
          </Value>
          {info.battery && <Value label="Battery" topic="battery">{batteryText(app, true)}</Value>}
          {pad && (
            <Value label="Gamepad" about="What the gamepad of the kit sends. It is only shown: the robot does not obey it.">
              {`${pad.axes.map((a) => a.toFixed(1)).join(', ')}; ${pad.buttons.flatMap((on, i) => (on ? [i + 1] : [])).join(', ') || 'no button'}`}
            </Value>
          )}
        </div>
        <p>Every servo tells its angle, temperature and voltage. None tells its load.</p>
        <Open to="/servos">Open Servos</Open>
        {otherSensors(info).map((s) => <LinkRow key={s.name} label={s.title} to={`/sensors/${s.name}`} />)}
      </section>
      <section className="job">
        <h2 className="big">Computer</h2>
        <div className="lines">
          <Value label="Signal" topic="signal">{signalNow(app).word}</Value>
        </div>
        <Open to="/computer">Open Computer</Open>
      </section>
    </div>
  ); // prettier-ignore
}
