// Check servos: the robot tries each of its servos by itself. The page says before what will move, and after what was found.
import { useEffect, useState } from 'react';
import type { SelfCheck } from '../../contract/http.ts';
import { api } from '../../robot/api.ts';
import { busyMoving, jointOf, upper } from '../../robot/words.ts';
import { whenText } from '../../robot/media.ts';
import { useApp } from '../../ui/app.ts';
import { said } from '../../ui/asked.ts';
import { Button, Hold } from '../../ui/buttons.tsx';
import { Box, Mistake } from '../../ui/form.tsx';
import { Facts, Result, Table } from '../../ui/table.tsx';
import { RECORDED } from '../../ui/shut-down.tsx';
import { temps } from '../../ui/temp.tsx';
import { whyNotNow } from './restart.tsx';

/** How far it turned. */
const range = ({ low, high }: NonNullable<SelfCheck['servos'][number]['reached']>) =>
  [low, high].map((at) => (at === undefined ? '-' : Math.round((at * 180) / Math.PI))).join(' to ');
/** What is to be said beside the word and the range: what is wrong, what was set, or why it is not checked. */
const more = ({ result, text, reached }: SelfCheck['servos'][number]) => {
  if (result === 'in_progress' || text === 'Not checked.') return '';
  return result === 'good' && reached ? text.replace(/^Turns from .*?\.( |$)/, '') : text;
};
const minutes = (seconds: number) => (seconds < 60 ? 'less than 1 min' : `about ${Math.round(seconds / 30) / 2} min`);

const WORDS = { not_checked: 'Not checked', in_progress: 'In progress', good: 'Passed', attention: 'Failed' } as const;
type Servo = SelfCheck['servos'][number];

/** Every servo at its fixed place, leg by leg and then the arm, before, during and after a check. In two halves, so that all
 are in view. */
function Servos({ servos }: { servos: Servo[] }) {
  const { info } = useApp();
  const half = Math.ceil(servos.length / 2);
  const ranges = servos.some((s) => s.reached); // before the first check there are none
  return (
    <div className="two24">
      {[servos.slice(0, half), servos.slice(half)].map((part, i) => (
        <Table
          key={i}
          label={`Servos, part ${i + 1}`}
          columns={[
            { head: 'Servo', of: (s: Servo) => s.title },
            {
              head: 'Result',
              of: (s: Servo) => (
                <>
                  <Result word={WORDS[s.result]} />
                  {more(s) && <small>{temps(more(s), jointOf(info, s.joint)?.temperature?.[1])}</small>}
                </>
              ),
            },
            ...(ranges ? [{ head: 'Range (deg)', of: (s: Servo) => s.reached && range(s.reached), number: true }] : []),
          ]}
          rows={part}
          keyOf={(s) => s.joint}
        />
      ))}
    </div>
  );
}

/** What came of it: in words above the counts, and what the robot itself cannot find. */
function LastCheck({ check, again }: { check: SelfCheck; again: () => void }) {
  const app = useApp();
  const { info, live, confirm } = app;
  const arm = info.joints.some((j) => j.direct);
  const undo = () => void api.undoSelfCheck().then(again, (e: unknown) => live.note(said(e)));
  return (
    <>
      {check.ended && <p>{temps(check.ended)}</p>}
      {check.notes.map((note) => (
        <p key={note}>{temps(note)}</p>
      ))}
      {check.can_undo && (
        <div className="acts">
          <Button why={whyNotNow(app)} act={(el) =>
              confirm(el, { title: 'Undo what the robot set?', text: 'The programs restart.', yes: 'Undo' }, undo)
            }>
            Undo...
          </Button>
        </div>
      )}
      {check.servos.some((s) => s.result === 'good') && (
        <p className="soft">
          The robot can't tell if a hip{arm && ' or an arm joint'} is mounted slightly off. Check by eye: the middle
          legs point straight out{arm && ', and the folded arm points straight ahead'}.
        </p>
      )}
    </>
  ); // prettier-ignore
}

export function CheckServos() {
  const { state, live, view, info } = useApp();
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
  if (!check) return <Box title="Check servos" wide><p>{wrong || 'Loading...'}</p></Box>; // prettier-ignore
  const stopped = state?.status === 'stopped';
  const ready = state !== undefined && !busyMoving(state) && state.posture !== 'not_known';
  const count = (result: Servo['result']) => check.servos.filter((s) => s.result === result).length;
  return (
    <Box title="Check servos" wide>
      {running ? (
        <>
          <p role="status">
            Now: {check.doing ? `${check.doing}.` : 'Finishing...'} {upper(minutes(check.left))} left.
          </p>
          <p>Keep hands away and keep this tab in front. The robot also stops if you lift it.</p>
        </>
      ) : (
        <>
          <p>
            The robot raises its arm and turns each joint, then stands up and turns one leg after the other, with rests
            in between. At the end it lies down. {upper(minutes(check.takes))}. If it stands, it lies down first.
          </p>
          <p>
            If a knee is off, the robot corrects it automatically and restarts its programs. You can undo that here.
          </p>
          <p>
            Put it on a flat, firm floor with 40 cm free around and above it, and nothing in the gripper. Keep this tab in front and watch the robot: when you leave the tab the check pauses, and after 1 min it lies down.
          </p>
          <LastCheck check={check} again={again} />
        </>
      )}
      <Mistake>{wrong}</Mistake>
      <div className="acts">
        {running ? (
          <Button act={() => void api.endSelfCheck().then(again, (e: unknown) => live.note(said(e)))}>Cancel</Button>
        ) : (
          <Hold
            ask="Start the check"
            why={info.replay ? RECORDED : stopped ? 'Clear the stop first' : ready ? '' : 'Lie down first'}
            act={() => void start()}
          >
            Hold to start
          </Hold>
        )}
      </div>
      <Facts
        list={[
          ['Last check', running ? 'Running' : check.time && whenText(check.time)],
          ['Passed', count('good')],
          ['Failed', count('attention')],
          ['Not checked', count('not_checked')],
        ]}
      />
      <Servos servos={check.servos} />
    </Box>
  ); // prettier-ignore
}
