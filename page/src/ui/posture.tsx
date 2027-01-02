// The switch between lying and standing. Its knob is slid to the other end: a touch alone, or a slide that ends short, does
// nothing. From the keyboard it asks.
import { useEffect, useRef, useState } from 'react';
import { blind, busyMoving, isDown, other, refusal, sentence } from '../robot/words.ts';
import { type App, useApp } from './app.ts';
import { pointerOf } from './controls.ts';
import { ToolSign } from './signs.tsx';
import './posture.css';

type End = 0 | 1;
/** Where the knob stands: 0 lying, 1 standing, between them when neither is true or nobody knows. */
function placeOf({ view, state }: App): End | 0.5 {
  if (blind(view) || !state) return 0.5;
  if (state.playing === 'stand') return 1;
  if (state.status === 'lying_down' || isDown(state)) return 0;
  return state.posture === 'standing' ? 1 : 0.5;
}
/** Why it cannot go to that end now; empty when it can. */
export function postureWhy(app: App, end: End): string {
  const { view, state, info } = app;
  if (blind(view) || !state) return 'No connection';
  const by = other(view);
  if (by && state.status !== 'stopped') return `${by.name} is in control`;
  const no = refusal(state, end ? 'stand' : 'lie_down');
  if (!no) return '';
  return no === 'stopped' ? 'Clear the stop first' : sentence({ error: no }, info);
}
/** What may be missing to the other end, in pixels. */
const SHORT = 6;

export function Posture() {
  const app = useApp();
  const { controls, live, state, confirm } = app;
  const place = placeOf(app);
  const busy = busyMoving(state);
  const ends = ([1, 0] as const).filter((end) => end !== place);
  const whys = ends.map((end) => postureWhy(app, end));
  const why = whys.every(Boolean) ? (whys[0] ?? '') : '';
  const box = useRef<HTMLSpanElement>(null);
  const knob = useRef<HTMLElement>(null);
  const finger = useRef<{ from: string; x: number; way: number; at: number }>(undefined);
  const [drag, setDrag] = useState<number>();
  const end = () => {
    finger.current = undefined;
    setDrag(undefined);
  };
  // whatever ends every hold ends the slide, and so does a robot that is no longer as it was
  useEffect(() => controls.onLetGo((from) => { if (from === undefined) end(); }), [controls]); // prettier-ignore
  useEffect(() => end, [place, busy]);
  const go = (to: End) => void (to ? live.stand() : live.lieDown());
  const hint = place === 1 ? 'Slide left to lie down' : place === 0 ? 'Slide right to stand up' : 'Slide to one end';
  return (
    <button
      type="button"
      role="switch"
      className={`psw ${why ? 'off' : ''} ${drag === undefined ? '' : 'drag'} ${busy ? 'busy' : ''}`}
      aria-label="Standing"
      data-tip={busy ? undefined : why || hint} // then the note above the row says what it does
      aria-checked={place === 1}
      aria-busy={busy}
      aria-disabled={why !== '' || undefined}
      onPointerDown={(e) => {
        if (e.button || finger.current || busy) return;
        if (why) live.note(why);
        else if (!knob.current?.contains(e.target as Node)) live.note(hint);
        else {
          e.currentTarget.setPointerCapture(e.pointerId);
          const way = (box.current?.offsetWidth ?? 0) - knob.current.offsetWidth - 4;
          finger.current = { from: pointerOf(e), x: e.clientX, way, at: place };
          setDrag(place);
        }
      }}
      onPointerMove={(e) => {
        const now = finger.current;
        if (now?.from !== pointerOf(e)) return;
        // from the middle the knob goes half as far as the finger, so that the way of the finger is always the same
        const by = (e.clientX - now.x) / now.way / (place === 0.5 ? 2 : 1);
        now.at = Math.max(0, Math.min(1, place + by));
        setDrag(now.at);
      }}
      onPointerUp={(e) => {
        const now = finger.current;
        if (now?.from !== pointerOf(e)) return;
        const to = ends.find((to) => Math.abs(now.at - to) * now.way <= SHORT);
        end();
        if (to === undefined) live.note(now.at === place ? hint : `Slide all the way to ${place ? 'lie down' : 'stand up'}`);
        else if (postureWhy(app, to)) live.note(postureWhy(app, to));
        else go(to);
      }}
      onPointerCancel={end}
      onClick={(e) => {
        if (e.detail || busy) return; // a finger or the mouse: the slide has done it
        const to = ends.find((_, i) => !whys[i]);
        if (to === undefined) live.note(why);
        else {
          const act = to ? 'Stand up' : 'Lie down';
          confirm(e.currentTarget, { title: `${act}?`, text: 'Keep hands away from the robot.', yes: act }, () => { go(to); });
        }
      }}
    >
      <span className={place === 0 ? 'now' : ''}>Lying</span>
      <span className="track" ref={box}>
        <ToolSign name="lying" />
        <ToolSign name="standing" />
        <i className="knob" ref={knob} style={{ left: `calc(2px + (100% - 4px - var(--knob)) * ${drag ?? place})` }}>
          {place !== 0.5 && <ToolSign name={place ? 'standing' : 'lying'} />}
        </i>
      </span>
      <span className={place === 1 ? 'now' : ''}>Standing</span>
    </button>
  ); // prettier-ignore
}
