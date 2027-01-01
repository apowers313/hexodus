// Check servos: the robot tries each of its servos by itself. The page says before what will move, and after what was found.
import { useEffect, useState } from 'react';
import type { SelfCheck } from '../contract/http.ts';
import { api, Refused } from '../robot/api.ts';
import { busyMoving, upper } from '../robot/words.ts';
import { useApp } from '../ui/app.ts';
import { Button, Hold } from '../ui/buttons.tsx';
import { Sign } from '../ui/signs.tsx';
import { temps } from '../ui/temp.tsx';
import { timeText } from './home.tsx';
import { short } from './legs.tsx';
import { LieFirst } from './settings.tsx';

const said = (error: unknown) => (error instanceof Refused ? error.message : "That didn't work. Try again.");
const minutes = (seconds: number) =>
  seconds < 60
    ? 'less than a minute'
    : `about ${Math.round(seconds / 30) / 2} minutes`.replace('about 1 minutes', 'about 1 minute');

const WORDS = { not_checked: 'Not checked', in_progress: 'In progress', good: 'Passed', attention: 'Failed' };
type Servo = SelfCheck['servos'][number];

/** Every servo at its fixed place, leg by leg and then the arm, before, during and after a check. */
function Servos({ servos }: { servos: Servo[] }) {
  const { info } = useApp();
  const legs = info.legs.map((leg) => ({ title: `${leg.title} leg`, of: leg.title, joints: leg.joints }));
  const inLegs = legs.flatMap((leg) => leg.joints);
  const others = servos.map((s) => s.joint).filter((name) => !inLegs.includes(name));
  const rest = { title: legs.length ? 'Arm' : 'Servos', of: '', joints: others };
  return (
    <div className="servos">
      {[...legs, rest].map(({ title, of, joints }) => {
        const own = servos.filter((s) => joints.includes(s.joint));
        return (
          own.length > 0 && (
            <section key={title}>
              <h2>{title}</h2>
              <ul>
                {own.map((s) => (
                  <li key={s.joint} className={s.result}>
                    <span>
                      {s.servo !== undefined && `${s.servo} `}
                      {short(s, of)}
                    </span>
                    <span className="word">
                      {s.result === 'good' && <Sign name="check" />}
                      {s.result === 'in_progress' && <Sign name="spin" />}
                      {s.result === 'attention' && <Sign name="caution" />}
                      {WORDS[s.result]}
                    </span>
                    {s.result !== 'in_progress' && s.text !== 'Not checked.' && <p>{temps(s.text)}</p>}
                  </li>
                ))}
              </ul>
            </section>
          )
        );
      })}
    </div>
  );
}

function Result({ check }: { check: SelfCheck }) {
  const { info, live } = useApp();
  const count = (result: Servo['result']) => check.servos.filter((s) => s.result === result).length;
  const [failed, passed, missed] = [count('attention'), count('good'), count('not_checked')];
  const arm = info.joints.some((j) => j.direct);
  return (
    <>
      <h2>Last check{check.time && `, ${timeText(Date.parse(check.time))}`}</h2>
      {check.ended && <p>{temps(check.ended)}</p>}
      <p role="status">
        {[failed > 0 && `${failed} failed`, `${passed} passed`, missed > 0 && `${missed} not checked`]
          .filter(Boolean)
          .join(', ')}
      </p>
      {check.notes.map((note) => (
        <p key={note}>{temps(note)}</p>
      ))}
      {check.can_undo && (
        <Hold
          ask="Undo what the robot set by itself, and restart its programs"
          act={() => void api.undoSelfCheck().catch((e: unknown) => live.note(said(e)))}
        >
          Hold to undo
        </Hold>
      )}
      {passed > 0 && (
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
      if (document.hidden) return; // nobody watches: the robot shall notice, and pause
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
    // the robot pauses when nobody asks any more, and goes on at once when this page is in front again
    const timer = setInterval(load, 1000);
    document.addEventListener('visibilitychange', load);
    return () => {
      gone = true;
      document.removeEventListener('visibilitychange', load);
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
          Now: {check.doing || 'Finishing'}. {upper(minutes(check.left))} left.
        </p>
        <p>
          Keep hands away, and keep this page in front. Stop works at any time. The robot also stops if you lift it.
        </p>
        <div>
          <Button act={() => void api.endSelfCheck().then(again, (e: unknown) => live.note(said(e)))}>
            End check and lie down
          </Button>
        </div>
        <Servos servos={check.servos} />
      </>
    );
  const checked = check.ended !== undefined || check.servos.some((s) => s.result !== 'not_checked');
  const ready = state !== undefined && !busyMoving(state) && state.posture !== 'not_known';
  return (
    <>
      <h1>Check servos</h1>
      <p>
        The robot turns each servo through its whole range by itself: whether it answers, follows and stays cool, and
        whether a leg is mounted wrong. A knee that is off it sets right by itself. You don't need it to use the robot. It helps after a repair, or when the robot walks badly.
      </p>
      <ul>
        <li>Put the robot on a flat, firm floor, with 40 cm free around and above it. Nothing in the gripper.</li>
        <li>If the robot stands, it lies down first.</li>
        <li>If legs or arm are out of place, it first raises and folds the arm and draws in the legs. You need not touch the robot.</li>
        <li>Then the arm rises and turns each joint, while the robot lies. After that the robot stands up and turns one leg after the other. In between it rests.</li>
        <li>It takes {minutes(check.takes)}. At the end the robot lies down with its arm folded.</li>
        <li>
          Keep this page in front and watch the robot: when you look at another page, it pauses, and after a minute it
          ends the check and lies down.
        </li>
      </ul>
      {wrong && <p className="err">{wrong}</p>}
      {state?.status === 'stopped' ? (
        <p>Clear the stop first.</p>
      ) : ready ? (
        <Hold look={checked ? '' : 'main'} ask="Start the check" act={() => void start()}>
          Hold to start
        </Hold>
      ) : (
        <LieFirst />
      )}
      {checked && <Result check={check} />}
      <Servos servos={check.servos} />
    </>
  ); // prettier-ignore
}
