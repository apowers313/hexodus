// Check servos: the robot tries each of its servos by itself. The page says before what will move, and after what was found.
import { useEffect, useState } from 'react';
import type { SelfCheck } from '../contract/http.ts';
import { api, Refused } from '../robot/api.ts';
import { isDown } from '../robot/words.ts';
import { useApp } from '../ui/app.ts';
import { Button, Hold, Mark } from '../ui/buttons.tsx';
import { Sign } from '../ui/signs.tsx';
import { timeText } from './home.tsx';
import { LieFirst } from './settings.tsx';

const said = (error: unknown) => (error instanceof Refused ? error.message : "That didn't work. Try again.");
const minutes = (seconds: number) =>
  seconds < 60
    ? 'less than a minute'
    : `about ${Math.round(seconds / 30) / 2} minutes`.replace('about 1 minutes', 'about 1 minute');

/** One servo: its number, its place, and what is wrong with it, if anything. */
function Servo({ servo }: { servo: SelfCheck['servos'][number] }) {
  const { title, result, text } = servo;
  return (
    <div className="line">
      <span>
        {servo.servo !== undefined && `${servo.servo} `}
        {title}
      </span>
      {result === 'attention' && <Mark level="caution" />}
      {result === 'good' && <span>Good</span>}
      {result === 'good' && <Sign name="check" />}
      {result === 'not_checked' && <span>Not checked</span>}
      {result === 'attention' && <span className="hint">{text}</span>}
    </div>
  );
}

function Result({ check }: { check: SelfCheck }) {
  const { info, state } = useApp();
  const bad = check.servos.filter((s) => s.result === 'attention');
  const missed = check.servos.filter((s) => s.result === 'not_checked');
  const good = check.servos.length - bad.length - missed.length;
  const arm = info.joints.some((j) => j.direct);
  return (
    <>
      <h2>Last check{check.time && `, ${timeText(Date.parse(check.time))}`}</h2>
      {check.ended && <p>{check.ended}</p>}
      <p role="status">
        {check.servos.length > 0 &&
          [
            bad.length > 0 && `${bad.length} ${bad.length > 1 ? 'need' : 'needs'} attention`,
            `${good} good`,
            missed.length > 0 && `${missed.length} not checked`,
          ]
            .filter(Boolean)
            .join(', ')}
      </p>
      {check.notes.map((note) => (
        <p key={note}>{note}</p>
      ))}
      <div className="lines">
        {[...bad, ...check.servos.filter((s) => s.result !== 'attention')].map((s) => (
          <Servo key={s.joint} servo={s} />
        ))}
      </div>
      {state && good > 0 && (
        <p className="soft">
          The robot cannot feel whether a hip{arm && ' or a joint of the arm'} is mounted a little askew. Look at it:
          the middle legs point straight out to the sides{arm && ', and the folded arm points straight ahead'}.
        </p>
      )}
    </>
  );
}

export function CheckServos() {
  const { state, live, view } = useApp();
  const [check, setCheck] = useState<SelfCheck>();
  const [wrong, setWrong] = useState('');
  const [asked, ask] = useState(0);
  const running = check?.running === true;
  useEffect(() => {
    let gone = false;
    const load = () => {
      if (document.hidden) return; // nobody watches: the robot shall notice
      void api.selfCheck().then(
        (now) => {
          if (gone) return;
          setCheck(now);
          setWrong('');
        },
        (e: unknown) => {
          if (!gone) setWrong(said(e));
        },
      );
    };
    load();
    // the robot ends the check when nobody asks any more
    const timer = setInterval(load, 1000);
    return () => {
      gone = true;
      clearInterval(timer);
    };
  }, [asked]);
  const again = () => ask((n) => n + 1);
  const start = async () => {
    try {
      if (view.inControl) await live.release();
      await api.startSelfCheck();
    } catch (e) {
      live.note(said(e));
    }
    again();
  };
  if (!check) return <><h1>Check servos</h1><p>{wrong || 'Asking the robot...'}</p></>; // prettier-ignore
  if (running)
    return (
      <>
        <h1>Checking servos</h1>
        <p role="status">
          Now: {check.doing || 'Finishing'}. Takes {minutes(check.left)} more.
        </p>
        <progress max={check.takes} value={check.takes - check.left} />
        <p>Keep hands away, and keep this screen open. Stop works at any time. The robot also stops if you lift it.</p>
        <div>
          <Button act={() => void api.endSelfCheck().then(again, (e: unknown) => live.note(said(e)))}>
            End check and lie down
          </Button>
        </div>
      </>
    );
  const ready = state !== undefined && isDown(state) && state.posture === 'lying';
  return (
    <>
      <h1>Check servos</h1>
      <p>
        The robot tries each servo by itself: whether it answers, follows and stays cool, and whether a leg is mounted
        wrong. You don't need it to use the robot. It helps after a repair, or when the robot walks badly.
      </p>
      <ul>
        <li>Put the robot on a flat, firm floor, with 40 cm free around and above it. Nothing in the gripper.</li>
        <li>First the arm rises and turns each joint, while the robot lies. Then the robot stands up and lifts one leg after the other.</li>
        <li>It takes {minutes(check.takes)}. At the end the robot lies down with its arm folded.</li>
      </ul>
      {wrong && <p className="err">{wrong}</p>}
      {state?.status === 'stopped' ? (
        <p>Clear the stop first.</p>
      ) : ready ? (
        <Hold look={check.servos.length ? '' : 'main'} ask="Start the check" act={() => void start()}>
          Hold to start
        </Hold>
      ) : (
        <LieFirst />
      )}
      {(check.servos.length > 0 || check.ended) && <Result check={check} />}
    </>
  ); // prettier-ignore
}
