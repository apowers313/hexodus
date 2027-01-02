// Picking something up, on Home: what is drawn into the camera picture, the touch that puts the mark and turns its bars, and
// the one button that is held. Nothing moves from a press on the picture.
import { type PointerEvent, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react';
import type { Lens } from '../contract/sensors.out.ts';
import { measured } from '../robot/moves.ts';
import { place } from '../robot/shape.ts';
import { ready, slow, useApp } from './app.ts';
import { Button } from './buttons.tsx';
import { pointerOf } from './controls.ts';
import { useControls } from './groups.tsx';
import { type Eye, type Mark, turnBars } from './mark.ts';
import { ActSign, ToolSign } from './signs.tsx';
import type { Does, Step } from './take.ts';
import type { Picture } from './thing.ts';
import './pickup.css';

/** What the robot does for it goes on while the view is open, and stops with the page. */
export function useTaking() {
  const { controls } = useApp();
  const { take } = controls;
  const taking = useSyncExternalStore(controls.subscribe, take.get);
  const { view } = taking;
  useEffect(() => {
    if (!view) return;
    const ticks = setInterval(() => take.tick(), 50);
    // a second finger anywhere ends the hold
    const second = (e: globalThis.PointerEvent) => take.second(pointerOf(e));
    document.addEventListener('pointerdown', second, true);
    return () => {
      clearInterval(ticks);
      document.removeEventListener('pointerdown', second, true);
    };
  }, [take, view]);
  return taking;
}
/** The camera as it looks now; undefined while nobody knows. */
export function useEye(lens: Lens | undefined, frame: string | undefined): Eye | undefined {
  const { info, shape, state, controls } = useApp();
  const seat = shape && frame !== undefined && place(shape, measured(info, state)).get(frame);
  return shape && seat && lens ? { controls, info, shape, seat, lens } : undefined;
}

const path = (points: [number, number][]) => `M${points.map((p) => p.map((v) => v.toFixed(1)).join(' ')).join('L')}`;
/** In the picture: the edge of what the hand reaches, and two bars, or a ring where the hand cannot come down. */
export function MarkDrawn({ mark: { at, jaws, zone }, wide }: { mark: Mark; wide: number }) {
  const bars = jaws?.lines.map(path).join('');
  const shapes = (under: string) => (
    <>
      {zone.length > 2 && <path className={`zone ${under}`} d={`${path(zone)}Z`} />}
      {bars && <path className={`bars ${under}`} d={bars} />}
      {!bars && at && <circle className={under} cx={at[0]} cy={at[1]} r={wide / 28} />}
    </>
  );
  return (
    <g data-path="mark">
      {shapes('under')}
      {shapes('')}
    </g>
  );
}

/** The picture as it is on the screen now, point by point; undefined where the browser gives none. */
function pixelsOf(sheet: HTMLElement | null, width: number, height: number): Picture | undefined {
  const img = sheet?.closest('.home')?.querySelector<HTMLImageElement>('.cam img');
  const paper = document.createElement('canvas');
  [paper.width, paper.height] = [width, height];
  const pen = paper.getContext('2d', { willReadFrequently: true });
  if (!img?.naturalWidth || !pen) return undefined;
  pen.drawImage(img, 0, 0, width, height);
  return { data: pen.getImageData(0, 0, width, height).data, width, height };
}
const SLIPS = 8; // pixels that a finger may roll on the handle before it turns it
/** Over the picture: a press puts the mark there, the round handle turns the bars. */
export function MarkTouch({ eye, mark: { at, jaws }, size: [w, h] }: { eye: Eye; mark: Mark; size: [number, number] }) {
  const { live } = useApp();
  const { take } = eye.controls;
  const { set, held, goes } = take.get();
  const sheet = useRef<HTMLDivElement>(null);
  const finger = useRef<{ from: string; x: number; y: number; turns: boolean; led: boolean; sees: Picture | undefined }>(undefined); // prettier-ignore
  const [angle, setAngle] = useState<number>();
  const last = useRef(0);
  const turns = jaws && at && set && !held && !goes;
  /** where the picture lies in this sheet, and how large one of its pixels is */
  const box = () => {
    const r = sheet.current?.getBoundingClientRect() ?? new DOMRect();
    const k = Math.min(r.width / w, r.height / h);
    return { k, x: r.left + (r.width - w * k) / 2, y: r.top + (r.height - h * k) / 2, r };
  };
  const pixel = (e: PointerEvent): [number, number] => {
    const { k, x, y } = box();
    return [(e.clientX - x) / k, (e.clientY - y) / k];
  };
  const puts = (e: PointerEvent) => {
    const [u, v] = pixel(e);
    if (u < 0 || v < 0 || u > w || v > h || goes || held) return;
    if (!take.press(eye.seat, eye.lens, u, v, finger.current?.sees ?? pixelsOf(sheet.current, w, h)))
      live.note('No floor there');
  };
  const handle = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = handle.current;
    if (!el || !turns) return;
    const { k, x, y, r } = box();
    const far = Math.max((jaws.apart * k) / 2 + 24, 44);
    // the bars are alike: of both ends of the line between them the handle stays at the one where it was led to
    const to = angle ?? jaws.turn + Math.PI * Math.round((last.current - jaws.turn) / Math.PI);
    el.style.left = `${x - r.left + at[0] * k + far * Math.cos(to)}px`;
    el.style.top = `${y - r.top + at[1] * k + far * Math.sin(to)}px`;
  });
  const down = (e: PointerEvent, turning: boolean) => {
    e.stopPropagation();
    if (e.button || finger.current) return;
    finger.current = {
      from: pointerOf(e),
      x: e.clientX,
      y: e.clientY,
      turns: turning,
      led: false,
      sees: turning ? undefined : pixelsOf(sheet.current, w, h),
    };
    e.currentTarget.setPointerCapture(e.pointerId);
    if (!turning) puts(e);
  };
  const move = (e: PointerEvent) => {
    const on = finger.current;
    if (on?.from !== pointerOf(e)) return;
    if (!on.turns) {
      puts(e);
      return;
    }
    on.led ||= Math.hypot(e.clientX - on.x, e.clientY - on.y) > SLIPS;
    if (!on.led || !at) return;
    const [u, v] = pixel(e);
    const to = Math.atan2(v - at[1], u - at[0]);
    last.current = to;
    setAngle(to);
    turnBars(eye, to);
  };
  const up = (e: PointerEvent, clicked: boolean) => {
    const on = finger.current;
    if (on?.from !== pointerOf(e)) return;
    finger.current = undefined;
    setAngle(undefined);
    // a tap is for what lies under the handle
    if (on.turns && !on.led && clicked) puts(e);
  };
  const ends = {
    onPointerMove: move,
    onPointerUp: (e: PointerEvent) => { up(e, true); },
    onPointerCancel: (e: PointerEvent) => { up(e, false); },
  }; // prettier-ignore
  return (
    <div className="marks" ref={sheet} onPointerDown={(e) => { down(e, false); }} {...ends}>
      {turns && (
        <div ref={handle} className={`markbead ${angle === undefined ? '' : 'on'}`} title="Turn the bars" aria-hidden="true"
          onPointerDown={(e) => { down(e, true); }} {...ends}>
          <ActSign id="arm-left" />
        </div>
      )}
    </div>
  ); // prettier-ignore
}

const STEPS: Record<Exclude<Step, ''>, string> = { walk: 'Stepping closer', over: 'Going over it', down: 'Going down', close: 'Closing', open: 'Opening', up: 'Lifting' }; // prettier-ignore
const DOES: Record<Exclude<Does, ''>, string> = { take: 'Hold to grab', put: 'Hold to put down', lift: 'Hold to lift', walk: 'Hold to step closer', look: 'Hold to look down' }; // prettier-ignore
/** The one button that is held. Its words say what a hold does, and while it is held what goes on. */
export function GrabButton() {
  const app = useApp();
  const [controls] = useControls();
  const { does, why, step, ended, goes, held } = controls.take.get();
  const { live } = app;
  useEffect(() => {
    if (ended) live.note(ended);
  }, [live, ended]);
  const can = ready(app, 'joints') && !slow(app.view) && !goes && (held || does !== '');
  const word = goes ? 'Looking down' : held ? (step ? STEPS[step] : 'Let go') : does ? DOES[does] : why || DOES.take;
  return (
    <button type="button" className={`grab ${held && step ? 'on' : ''} ${can ? '' : 'off'}`} data-act="take-hold"
      aria-label={word} aria-keyshortcuts="B" aria-disabled={!can || undefined}>
      <span>{word}</span>
      <span className="sizer" aria-hidden="true">{DOES.walk}</span>
    </button>
  ); // prettier-ignore
}
/** Looks at the floor, to pick something up; pressed again the camera looks ahead. */
export function PickUpSign() {
  const app = useApp();
  const [controls] = useControls();
  const { view } = controls.take.get();
  const off = !view && (!ready(app, 'joints') || slow(app.view) !== '');
  const name = view ? 'Look ahead again' : 'Pick up from the floor';
  return (
    <button type="button" className={`b tool ${view ? 'up' : ''} ${off ? 'off' : ''}`} aria-label={name} data-tip={name}
      aria-keyshortcuts="P" aria-pressed={view} aria-disabled={off || undefined} data-go="take-view">
      <ToolSign name="pick" />
    </button>
  ); // prettier-ignore
}
/** The gripper as it is. A press opens or closes it, and the same again stops it. What it holds it never drops by a tap. */
export function GripSign() {
  const app = useApp();
  const [controls, { on }] = useControls();
  const grip = app.info.joints.find((j) => j.direct && j.opening);
  if (!grip) return null;
  const [closed, open] = grip.opening ?? [0, 1];
  const holds = !!app.state?.gripped;
  const wide = ((controls.armNow()?.[grip.name] ?? closed) - closed) / (open - closed) > 0.5;
  const goes = ['grip-open', 'grip-close'].find((id) => on.includes(id));
  const id = goes ?? (wide ? 'grip-close' : 'grip-open');
  const why = holds ? 'Holding something. To drop it: More, Arm and gripper' : goes ? '' : controls.blocked(id);
  return (
    <Button look="tool" name={holds ? 'Holding' : goes ? 'Stop the gripper' : wide ? 'Close gripper' : 'Open gripper'}
      why={why} act={() => controls.go(id)}>
      <ActSign id={wide ? 'grip-open' : 'grip-close'} />
    </Button>
  ); // prettier-ignore
}
