// Sounds: which chime the robot plays when, or none, and a way to hear each here and on the robot. A change counts at once.
import { useEffect, useState } from 'react';
import type { Chime, ChimeRow, Chimes } from '../../contract/http.ts';
import { api } from '../../robot/api.ts';
import { useApp } from '../../ui/app.ts';
import { said, useAsked } from '../../ui/asked.ts';
import { Button, Switch } from '../../ui/buttons.tsx';
import { Box, Mistake } from '../../ui/form.tsx';
import { chimeNames, wave } from '../../ui/wave.ts';
import './sounds.css';

const OFF = 'off';
/** What happens without a warning when one of these is off. The robot waits as long as before all the same. */
const UNHEARD: Record<string, string> = {
  sleep: 'Off: the robot lies down without warning when nobody has been in control for a while.',
  must_lie_down: 'Off: the robot lies down without warning when it is too hot or the battery is empty.',
  about_to_move: 'Off: the robot starts moving without warning when a program or the assistant drives it.',
  something_wrong: 'Off: when the robot stops because of a fault, only the website says so.',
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
  const [chimes, again, wrong] = useAsked<Chimes>(askChimes, 3000);
  return (
    <Box title="Sounds" wide>
      {wrong && <p className="err">{wrong}</p>}
      {chimes && !chimes.sounds && (
        <p>
          All sounds are off: the robot's settings file has <code>sounds = false</code>.
        </p>
      )}
      <div className="snd head" aria-hidden="true">
        <span>Sound</span>
        <span>On</span>
        <span>Chime</span>
        <span>Play</span>
      </div>
      {chimes?.situations.map((row) => (
        <Situation key={row.name} row={row} chimes={chimes} saved={again} />
      ))}
    </Box>
  );
}

function Situation({ row, chimes, saved }: { row: ChimeRow; chimes: Chimes; saved: () => void }) {
  const { live } = useApp();
  const { name, title, chime: now, original } = row;
  const on = now.chime !== OFF;
  const [own, setOwn] = useState<string>(); // the text in the field, while it is not stored
  const [checked, setChecked] = useState<Chime>();
  const [before, setBefore] = useState(original); // what the switch brings back
  const names = chimeNames(chimes.library.map(({ chime }) => chime.notes));
  const fitting = chimes.library
    .map(({ chime }, i) => ({ chime, title: names[i] }))
    .filter(({ chime }) => chime.seconds <= row.longest);
  const known = fitting.some(({ chime }) => chime.chime === now.chime);
  const writes = on && (own !== undefined || !known);
  const text = own ?? now.chime;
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
  const answer = own === undefined ? now : checked?.chime === own ? checked : undefined;
  const problem = answer?.problem;
  const why = !on ? 'This sound is off' : (problem ?? (answer?.notes.length ? '' : 'Enter notes first'));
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
    <section aria-label={title} className="snd">
      <span className="name">{title}</span>
      <Switch
        bare
        label={title}
        on={on}
        set={(wanted) => {
          if (!wanted) setBefore(now.chime);
          store(wanted ? before : OFF);
        }}
      />
      <select
        aria-label={`Chime: ${title}`}
        disabled={!on}
        value={writes ? '' : on ? now.chime : before}
        onChange={(e) => {
          if (e.target.value) store(e.target.value);
          else setOwn(now.chime);
        }}
      >
        {fitting.map(({ title: of, chime }) => (
          <option key={chime.chime} value={chime.chime}>
            {of}
          </option>
        ))}
        <option value="">Custom...</option>
      </select>
      <span className="play">
        <Button
          why={why}
          act={() => {
            if (answer) hearHere(answer).catch(() => live.note("This browser didn't play it"));
          }}
        >
          Play here
        </Button>
        <Button
          why={chimes.sounds ? why : "The robot's settings file silences it"}
          act={() => {
            api.playChime({ chime: text }).catch((error: unknown) => live.note(said(error)));
          }}
        >
          Play on robot
        </Button>
      </span>
      {(now.chime !== original || own !== undefined) && (
        <span className="reset">
          <Button act={() => store(original)}>Reset</Button>
        </span>
      )}
      {row.problem && <p className="err">{row.problem}</p>}
      {!on && UNHEARD[name] && <p className="soft">{UNHEARD[name]}</p>}
      {writes && (
        <form
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            if (answer && !problem) store(text);
          }}
        >
          <span>
            <input
              aria-label={`Notes: ${title}`}
              value={text}
              maxLength={1000}
              autoCapitalize="off"
              autoCorrect="off"
              spellCheck={false}
              aria-invalid={problem !== undefined}
              aria-describedby={`${name}-rule`}
              onChange={(e) => setOwn(e.target.value)}
            />
            {own !== undefined && (
              <Button submit why={why}>
                Save
              </Button>
            )}
          </span>
          <small id={`${name}-rule`}>
            <code>C6:0.2</code> = the note C6 for 0.2 s. <code>F#6</code>, <code>Eb6</code> = sharp, flat.{' '}
            <code>-:0.2</code> = rest. Max {row.longest} s.
          </small>
          <Mistake>{problem}</Mistake>
        </form>
      )}
    </section>
  );
}
