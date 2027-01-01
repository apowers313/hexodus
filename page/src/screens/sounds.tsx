// Settings, Sounds: which chime the robot plays when, or none, and a way to hear each here and on the robot.
import { useEffect, useState } from 'react';
import type { Chime, ChimeRow, Chimes } from '../contract/http.ts';
import { api } from '../robot/api.ts';
import { useApp } from '../ui/app.ts';
import { Button, Switch } from '../ui/buttons.tsx';
import { wave } from '../ui/wave.ts';
import { LieFirst, mayRestart, RestartButton, said, useAsked } from './settings.tsx';
import './sounds.css';

const OFF = 'off';
/** What happens without a warning when one of these is off. The robot waits as long as before all the same. */
const UNHEARD: Record<string, string> = {
  sleep: 'Off: when nobody is in control for a while, the robot lies down without a sound before it.',
  must_lie_down: 'Off: when it is too hot or its battery is empty, the robot lies down without a sound before it.',
  about_to_move: 'Off: when a program or the assistant moves the robot, it starts without a sound before it.',
  something_wrong: 'Off: when the robot stops by itself because something is wrong, only the page says so.',
};
let player: HTMLAudioElement | undefined;
async function hearHere(chime: Chime) {
  player?.pause();
  if (player) URL.revokeObjectURL(player.src);
  player = new Audio(URL.createObjectURL(new Blob([wave(chime.notes)], { type: 'audio/wav' })));
  await player.play();
}

const askChimes = () => api.chimes();
export function Sounds() {
  const app = useApp();
  const [chimes, again, wrong] = useAsked<Chimes>(askChimes, 3000);
  const waits = chimes?.situations.some((row) => row.next.chime !== row.now);
  return (
    <>
      <h1>Sounds</h1>
      <p>What the robot plays when. What you order on a page is silent.</p>
      {wrong && <p className="err">{wrong}</p>}
      {chimes && !chimes.sounds && (
        <p>
          All are silent now: the robot's settings file says <code>sounds = false</code>.
        </p>
      )}
      {waits && (
        <div className="answer">
          <p role="status">Saved. The robot plays the earlier chimes until its programs restart.</p>
          {mayRestart(app) ? <RestartButton /> : <LieFirst />}
        </div>
      )}
      <div className="lines sounds">
        {chimes?.situations.map((row) => (
          <Situation key={row.name} row={row} chimes={chimes} saved={again} />
        ))}
      </div>
    </>
  );
}

function Situation({ row, chimes, saved }: { row: ChimeRow; chimes: Chimes; saved: () => void }) {
  const { live } = useApp();
  const { name, title, next, original } = row;
  const on = next.chime !== OFF;
  const [own, setOwn] = useState<string>(); // the text in the field, while it is not stored
  const [checked, setChecked] = useState<Chime>();
  const [before, setBefore] = useState(original); // what the switch brings back
  const fitting = chimes.library.filter(({ chime }) => chime.seconds <= row.longest);
  const known = fitting.some(({ chime }) => chime.chime === next.chime);
  const writes = on && (own !== undefined || !known);
  const text = own ?? next.chime;
  useEffect(() => {
    if (own === undefined) return;
    let old = false;
    const timer = setTimeout(() => {
      api.checkChime({ chime: own, situation: name }).then(
        (found) => {
          if (!old) setChecked(found);
        },
        (error: unknown) => live.note(said(error)),
      );
    }, 200);
    return () => {
      old = true;
      clearTimeout(timer);
    };
  }, [own, name, live]);
  const answer = own === undefined ? next : checked?.chime === own ? checked : undefined;
  const problem = answer?.problem;
  const why = !on ? 'It is off.' : (problem ?? (answer?.notes.length ? '' : 'Write notes first.'));
  const store = (chime: string) => {
    api.setChime({ situation: name, chime }).then(
      () => {
        setOwn(undefined);
        saved();
      },
      (error: unknown) => live.note(said(error)),
    );
  };
  return (
    <section aria-label={title}>
      <span>
        <b>{title}</b>
      </span>
      <Switch
        bare
        label={title}
        on={on}
        set={(wanted) => {
          if (!wanted) setBefore(next.chime);
          store(wanted ? before : OFF);
        }}
      />
      {row.problem && <p className="err">{row.problem}</p>}
      {on ? (
        <label>
          Chime
          <select
            value={writes ? '' : next.chime}
            onChange={(e) => {
              if (e.target.value) store(e.target.value);
              else setOwn(next.chime);
            }}
          >
            {fitting.map(({ title: of, chime }) => (
              <option key={chime.chime} value={chime.chime}>
                {of}
                {chime.chime === original && ' (original)'}
              </option>
            ))}
            <option value="">Own notes</option>
          </select>
        </label>
      ) : (
        UNHEARD[name] && <p>{UNHEARD[name]}</p>
      )}
      {writes && (
        <form
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            if (answer && !problem) store(text);
          }}
        >
          <label>
            Notes
            <input
              value={text}
              maxLength={1000}
              autoCapitalize="off"
              autoCorrect="off"
              spellCheck={false}
              aria-invalid={problem !== undefined}
              aria-describedby={`${name}-rule`}
              onChange={(e) => setOwn(e.target.value)}
            />
          </label>
          <p id={`${name}-rule`} className="soft">
            <code>C6:0.2</code> is a note of 0.2 seconds, <code>F#6</code> and <code>Eb6</code> are half tones,{' '}
            <code>-:0.2</code> is a rest. {row.longest} seconds at most.
          </p>
          {problem && (
            <p className="err" role="alert">
              {problem}
            </p>
          )}
          {own !== undefined && (
            <Button submit why={why}>
              Save
            </Button>
          )}
        </form>
      )}
      <div className="two">
        <Button
          why={why}
          act={() => {
            if (answer) hearHere(answer).catch(() => live.note('This browser did not play it.'));
          }}
        >
          Hear it here
        </Button>
        <Button
          why={chimes.sounds ? why : "The robot's settings file silences it."}
          act={() => {
            api.playChime({ chime: text }).catch((error: unknown) => live.note(said(error)));
          }}
        >
          Hear it on the robot
        </Button>
        {(next.chime !== original || own !== undefined) && (
          <Button act={() => store(original)}>Back to the original</Button>
        )}
      </div>
    </section>
  );
}
