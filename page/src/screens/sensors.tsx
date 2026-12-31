// Everything the robot measures of itself, live, and the small display that shows a text.
import { type ReactNode, useState } from 'react';
import { api } from '../robot/api.ts';
import { blind, bodyUnknown } from '../robot/words.ts';
import { useApp } from '../ui/app.ts';
import { Button, Open } from '../ui/buttons.tsx';
import { said } from './settings.tsx';
import { NONE, tiltWords, batteryText, networkText, type Topic, useExplain } from '../ui/values.tsx';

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
          else pop({ near, ask: false, label: 'Explanation', body: <><h2>{label}</h2><p>{about}</p></> }); // prettier-ignore
        }}
      >
        <span>{children}</span>
      </button>
    </div>
  );
}
const three = (values: number[], factor: number, unit: string) =>
  `${values.map((v) => (v * factor).toFixed(1)).join(', ')} ${unit}`;
const gigabytes = ([free, all]: readonly [number, number]) =>
  `${(free / 1e9).toFixed(1)} of ${(all / 1e9).toFixed(1)} GB free`;

export function Sensors() {
  const app = useApp();
  const { info, state, view } = app;
  const computer = blind(view) ? undefined : app.computer();
  const body = bodyUnknown(view) ? undefined : state;
  const motion = body?.imu.at(-1);
  const pad = body?.gamepad;
  return (
    <div className="calib stack">
      <section className="job">
        <h1>Body</h1>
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
        <Open to="/legs">Open servos</Open>
      </section>
      <section className="job">
        <h1>Computer</h1>
        <div className="lines">
          <Value label="Wi-Fi" topic="network">{computer ? networkText(computer.network) : NONE}</Value>
          <Value label="Temperature" topic="computer">{computer?.temperature === undefined ? NONE : `${Math.round(computer.temperature)} C`}</Value>
          <Value label="Load" about="How busy the processor is. 100% means that every core works all the time.">{computer ? `${Math.round(computer.load * 100)}%` : NONE}</Value>
          <Value label="Memory" about="What programs could still take.">{computer ? gigabytes(computer.memory) : NONE}</Value>
          <Value label="Storage" about="Free space on the memory card. Recordings and logs use it.">{computer ? gigabytes(computer.storage) : NONE}</Value>
        </div>
        <Open to="/computer">Open meters</Open>
      </section>
      <Display />
    </div>
  ); // prettier-ignore
}

function Display() {
  const { live } = useApp();
  const [text, setText] = useState('');
  const [wrong, setWrong] = useState('');
  return (
    <section className="job">
      <h1>Display on the robot</h1>
      <p id="display-rule">
        Your text takes the place of name and address for one minute. Up to 18 letters, digits and signs, without
        accents.
      </p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const plain = /^[ -~]+$/.test(text);
          setWrong(plain ? '' : 'Use plain letters, digits and signs only.');
          if (!plain) return;
          api.display({ text, seconds: 60 }).then(
            () => live.note('The display shows it'),
            (error: unknown) => setWrong(said(error)),
          );
        }}
      >
        <label>
          Text
          <input
            value={text}
            maxLength={18}
            aria-describedby="display-rule"
            onChange={(e) => setText(e.target.value)}
          />
        </label>
        {wrong && (
          <p className="err" role="alert">
            {wrong}
          </p>
        )}
        <Button submit look="main">
          Show text
        </Button>
      </form>
    </section>
  );
}
