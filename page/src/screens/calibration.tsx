// The guided calibration. Nothing moves by itself here: the robot is stopped with its motors off, its owner turns the joints.
import { type ReactNode, useEffect, useRef, useState } from 'react';
import type { JointInfo } from '../contract/http.ts';
import type { State } from '../contract/live.out.ts';
import { api, Refused } from '../robot/api.ts';
import { isMeasured, jointsOf, raw, type Spans, tiltOf, widen } from '../robot/calibration.ts';
import { deg, isDown, jointOf, numbered, other } from '../robot/words.ts';
import { useApp } from '../ui/app.ts';
import { LieButton, NextStep } from '../ui/banner.tsx';
import { BodyDrawing, LimbDrawing } from '../ui/body.tsx';
import { ServoNumber } from '../ui/servo.tsx';
import { Button } from '../ui/buttons.tsx';
import { RestartButton, said } from './settings.tsx';

type Step = 'stand' | 'joints' | 'zero' | 'level' | 'save';
const STEPS: [Step, string][] = [
  ['stand', 'Put the robot on a stand'],
  ['joints', 'Measure the joints'],
  ['zero', 'Set the zero pose'],
  ['level', 'Set level'],
  ['save', 'Finish'],
];
const LEVEL_MS = 2000;

export function CalibrationScreen() {
  const app = useApp();
  const { info, state, live, view, go } = app;
  const [begun, setBegun] = useState<Step>('stand');
  const [spans, setSpans] = useState<Spans>({});
  const [wrong, setWrong] = useState('');
  const [busy, setBusy] = useState(false);
  const imu = useRef<State['imu'] | null>(null);
  const held = state?.status === 'stopped' && isDown(state);
  const step: Step = begun === 'save' || held ? begun : 'stand';

  useEffect(() => {
    if (step !== 'joints') return;
    return live.subscribe(() => {
      const now = live.get().state;
      if (now) setSpans((old) => widen(old, raw(info, now)));
    });
  }, [step, live, info]);
  useEffect(() => {
    if (step !== 'level') return;
    let round = 0;
    return live.subscribe(() => {
      const now = live.get().state;
      if (!now || now.round === round) return;
      round = now.round;
      imu.current?.push(...now.imu);
    });
  }, [step, live]);

  const legs = info.legs.map((leg) => ({
    title: leg.title,
    joints: leg.joints.flatMap((n) => jointOf(info, n) ?? []),
  }));
  const inLegs = new Set(legs.flatMap((l) => l.joints));
  const others = info.joints.filter((j) => !inLegs.has(j));
  const got = info.joints.filter((j) => isMeasured(j, spans)).length;
  const short = (joint: JointInfo, leg: string) =>
    joint.title
      .slice(leg.length)
      .trim()
      .replace(/^./, (c) => c.toUpperCase());
  const cell = (joint: JointInfo) => {
    const span = spans[joint.name];
    const done = isMeasured(joint, spans);
    const turning = span && span[1] - span[0] > 0.1;
    return done && span ? (
      `${deg(span[0])} to ${deg(span[1])} deg`
    ) : (
      <span className={turning ? '' : 'soft'}>{turning ? 'Turn it to both ends' : 'Not measured'}</span>
    );
  };

  const start = () => {
    setSpans({});
    setWrong('');
    setBegun('joints');
    // the stop that this page asks for does not open its banner over the steps
    if (state?.status !== 'stopped') live.stop();
    live.setPanel(false);
  };
  const setZero = async () => {
    if (!state) return;
    setBusy(true);
    setWrong('');
    const joints = jointsOf(spans, raw(info, state));
    try {
      // The robot knows how far each joint may go and says so; a stop that lies a little further is cut to that.
      for (let left = info.joints.length; ; left--) {
        try {
          await api.calibrate({ joints });
          break;
        } catch (error) {
          const { part = '', allowed } = error instanceof Refused ? error.detail : {};
          const joint = joints[part];
          if (!joint || !allowed || left === 0 || Math.abs(joint.zero) > allowed[1]) throw error;
          joint.range = [Math.max(joint.range[0], allowed[0]), Math.min(joint.range[1], allowed[1])];
        }
      }
      setBegun('level');
    } catch (error) {
      const part = error instanceof Refused && error.code === 'outside_limits' ? error.detail.part : undefined;
      const joint = jointOf(info, part);
      const off = part === undefined ? undefined : joints[part]?.zero;
      setWrong(
        joint && off !== undefined
          ? `${numbered(joint)} is ${deg(Math.abs(off)) || 1} deg off. Correct it, then set the pose again.`
          : said(error),
      );
    }
    setBusy(false);
  };
  const setLevel = async () => {
    setBusy(true);
    setWrong('');
    imu.current = [];
    await new Promise((done) => setTimeout(done, LEVEL_MS));
    const samples = imu.current;
    imu.current = null;
    try {
      if (samples.length < 10)
        throw new Refused('no_data', {
          message: "The tilt sensor doesn't send enough. Check the cable of the control board.",
        });
      await api.calibrate({ tilt: tiltOf(samples) });
      setBegun('save');
    } catch (error) {
      setWrong(
        error instanceof Refused && error.code === 'outside_limits'
          ? "The robot moved or isn't level. Lay it down on level ground and try again."
          : said(error),
      );
    }
    setBusy(false);
  };
  const problem = wrong && (
    <p className="err" role="alert">
      {wrong}
    </p>
  );

  const body: Record<Step, () => ReactNode> = {
    stand: () => {
      if (
        !state ||
        view.stopping ||
        view.stop ||
        (state.status !== 'stopped' &&
          (other(view) !== null || state.status === 'moving' || state.status === 'lying_down'))
      )
        return (
          <>
            <p>The feet must hang free. Nothing moves by itself.</p>
            <NextStep drive />
          </>
        );
      return (
        <>
          <p>The feet must hang free. The robot stays stopped with its motors off until you are done.</p>
          {isDown(state) ? (
            <div>
              <Button look="main" act={start}>
                Start
              </Button>
            </div>
          ) : (
            <LieButton look="main" />
          )}
        </>
      );
    },
    joints: () => (
      <>
        <p>Turn each joint slowly by hand to both ends.</p>
        <p role="status">
          <b>
            {got} of {info.joints.length} measured
          </b>
        </p>
        {legs.length > 0 && (
          <div className="tablebox">
            <table>
              <thead>
                <tr>
                  <th>Leg</th>
                  {legs[0]?.joints.map((j) => (
                    <th key={j.name}>{short(j, legs[0]?.title ?? '')}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {legs.map((leg) => (
                  <tr key={leg.title}>
                    <td>{leg.title}</td>
                    {leg.joints.map((j) => (
                      <td key={j.name}>
                        <ServoNumber joint={j} />
                        {cell(j)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {others.length > 0 && (
          <div className="tablebox plainrows">
            <table>
              {Array.from({ length: Math.ceil(others.length / 3) }, (_, k) => others.slice(k * 3, k * 3 + 3)).map(
                (three) => (
                  <tbody key={three[0]?.name}>
                    <tr>
                      {three.map((j) => (
                        <th key={j.name} scope="col">
                          <ServoNumber joint={j} />
                          {j.title}
                        </th>
                      ))}
                    </tr>
                    <tr>
                      {three.map((j) => (
                        <td key={j.name}>{cell(j)}</td>
                      ))}
                    </tr>
                  </tbody>
                ),
              )}
            </table>
          </div>
        )}
        <div>
          <Button
            look="main"
            why={got < info.joints.length ? 'Measure all joints first' : ''}
            act={() => setBegun('zero')}
          >
            Continue
          </Button>
        </div>
      </>
    ),
    zero: () => (
      <>
        <p>Turn all legs and the limb until they look like this.</p>
        {info.legs.length > 0 && (
          <div className="zeropic">
            <BodyDrawing info={info} legsOnly />
          </div>
        )}
        {others.length > 0 && (
          <div className="limbpic zeropic">
            <LimbDrawing angles={{}} />
          </div>
        )}
        {problem}
        <div>
          <Button look="main" busy={busy} act={() => void setZero()}>
            Set pose
          </Button>
        </div>
      </>
    ),
    level: () => (
      <>
        <p>Take the robot off the stand and lay it on level ground.</p>
        {problem}
        <div>
          <Button look="main" busy={busy} act={() => void setLevel()}>
            Set level
          </Button>
        </div>
      </>
    ),
    save: () => (
      <>
        <p>The calibration is saved. The robot uses it after its programs restart.</p>
        <div>
          <RestartButton look="main" accepted={() => go('/')} />
        </div>
      </>
    ),
  };
  const at = STEPS.findIndex(([id]) => id === step);
  return (
    <div className="calib">
      <section className="job">
        <h1>Calibration</h1>
        <p>For repairs, for example after a servo was replaced. The robot works without it.</p>
        <ol className="steps">
          {STEPS.map(([id, title], i) => (
            <li
              key={id}
              className={i < at ? 'past' : i > at ? 'later' : 'now'}
              aria-current={i === at ? 'step' : undefined}
            >
              <h2>
                <i>{i + 1}</i>
                {title}
              </h2>
              {i === at && body[id]()}
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
