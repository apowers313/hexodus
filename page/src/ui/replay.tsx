// At the foot of the page of a recording that is played in place of a robot: that it is one, where it is, and how to go elsewhere.
import { useEffect, useState } from 'react';
import type { ReplayState, SetReplay } from '../contract/http.ts';
import { api } from '../robot/api.ts';
import { clock, whenText } from '../robot/media.ts';
import { useApp } from './app.ts';
import { said } from './asked.ts';
import { Button } from './buttons.tsx';
import './replay.css';

export function ReplayBar() {
  const { live } = useApp();
  const [state, setState] = useState<ReplayState>();
  useEffect(() => {
    const ask = () => void api.replay().then(setState, () => setState(undefined));
    ask();
    const timer = setInterval(ask, 500);
    return () => clearInterval(timer);
  }, []);
  const set = (wanted: SetReplay) => void api.setReplay(wanted).then(setState, (e: unknown) => live.note(said(e)));
  const place = state && `${clock(state.at)} of ${clock(state.length)}`;
  return (
    <section className="replay" aria-label="Replay">
      <b>Recording, not the robot</b>
      {state && (
        <>
          <Button act={() => set({ paused: !state.paused })}>{state.paused ? 'Play' : 'Pause'}</Button>
          <input type="range" aria-label="Place in the recording" aria-valuetext={place} min={0} max={state.length} step={0.1}
            value={state.at} onChange={(e) => set({ at: Number(e.target.value) })} />
          <span>{place}</span>
          <small>{whenText(state.time)}</small>
        </>
      )}
    </section>
  ); // prettier-ignore
}
