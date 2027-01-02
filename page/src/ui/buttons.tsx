// The kinds of button. A tap is a small rectangle, press-and-hold a pill with a ring, "moves while pressed" a dark ridged block.
import { type ReactNode, useEffect, useRef, useState } from 'react';
import { readable } from '../robot/words.ts';
import { useApp } from './app.ts';
import { pointerOf } from './controls.ts';
import { Sign } from './signs.tsx';

type Click = (el: HTMLButtonElement) => void;
/** Every kind of button has it. */
interface Dims {
  /** why it does nothing now: it is dimmed and says so when clicked; empty when it works */
  why?: string;
}
interface Tap extends Dims {
  children: ReactNode;
  act?: Click;
  look?: string;
  busy?: boolean;
  /** it does nothing yet, and says nothing */
  rests?: boolean;
  submit?: boolean;
  /** what it does, where it shows only a sign */
  name?: string;
  /** what it opens is open, or not */
  open?: boolean;
}
export function Button({ children, act, look = '', why, busy, rests, submit, name, open }: Tap) {
  const { live } = useApp();
  const off = why !== undefined && why !== '';
  return (
    <button
      type={submit ? 'submit' : 'button'}
      className={`b ${look} ${off ? 'off' : ''} ${busy ? 'busy' : ''} ${rests ? 'rests' : ''}`}
      aria-disabled={off || busy || rests || undefined}
      aria-label={name}
      aria-expanded={open}
      aria-busy={busy || undefined}
      {...(look.startsWith('tool') ? { 'data-tip': busy ? undefined : name } : { title: name })}
      onClick={(e) => {
        if (off || busy || rests) {
          e.preventDefault();
          if (off && !rests) live.note(why);
        } else act?.(e.currentTarget);
      }}
    >
      {busy && <Sign name="spin" />}
      <b>{children}</b>
    </button>
  );
}
export function Open({ to, children, look, why }: { to: string; children: ReactNode; look?: string } & Dims) {
  const { go } = useApp();
  return (
    <Button act={() => go(to)} look={look} why={why}>
      {children}
    </Button>
  );
}

/** Acts after one second of pressing. A click without a press asks instead. */
export function Hold({
  children,
  act,
  ask,
  look = '',
  why,
}: {
  children: string;
  act: () => void;
  ask: string;
  look?: string;
} & Dims) {
  const { confirm, controls, live } = useApp();
  const [phase, setPhase] = useState<'' | 'holding' | 'short'>('');
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const at = useRef([0, 0]);
  const by = useRef('');
  const done = useRef(act);
  useEffect(() => {
    done.current = why ? () => live.note(why) : act; // also when that began while the finger was on it
  });
  const end = () => {
    if (timer.current === undefined) return;
    clearTimeout(timer.current);
    timer.current = undefined;
    setPhase('short');
    setTimeout(() => setPhase((now) => (now === 'short' ? '' : now)), 1600);
  };
  useEffect(() => {
    const off = controls.onLetGo((from) => {
      if (from === undefined || from === by.current) end();
    });
    return () => {
      off();
      clearTimeout(timer.current);
      timer.current = undefined;
    };
  }, [controls]);
  return (
    <button
      type="button"
      className={`b hold ${look} ${phase} ${why ? 'off' : ''}`}
      aria-disabled={why ? true : undefined}
      onPointerDown={(e) => {
        if (why || e.button || timer.current !== undefined) return;
        by.current = pointerOf(e);
        at.current = [e.clientX, e.clientY];
        setPhase('holding');
        timer.current = setTimeout(() => {
          timer.current = undefined;
          setPhase('');
          done.current();
        }, 1000);
      }}
      onPointerMove={(e) => {
        if (pointerOf(e) !== by.current) return;
        const moved = e.clientX !== at.current[0] || e.clientY !== at.current[1];
        at.current = [e.clientX, e.clientY];
        // a finger keeps its button wherever it slides, so no leaving is told of it
        if (moved && !e.currentTarget.contains(document.elementFromPoint(e.clientX, e.clientY))) end();
      }}
      onPointerLeave={(e) => {
        if (pointerOf(e) !== by.current) return;
        // a line that appears above pushes the button away from under a still hand: that is not letting go
        if (e.clientX !== at.current[0] || e.clientY !== at.current[1]) end();
      }}
      onClick={(e) => {
        if (why) live.note(why);
        else if (e.detail === 0)
          confirm(e.currentTarget, { title: `${ask}?`, text: 'Keep hands away from the robot.', yes: ask }, act);
      }}
    >
      <i className="ringfill" />
      <b>{children}</b>
    </button>
  );
}

interface Choice<T> extends Dims {
  value: T;
  text: string;
}
/** One of a few. `why` dims one of them, or all. */
export function Seg<T extends string | number>(
  props: { list: Choice<T>[]; now: T; choose: (value: T) => void; label: string } & Dims,
) {
  const { live } = useApp();
  return (
    <span className="seg" role="group" aria-label={props.label}>
      {props.list.map(({ value, text, why = props.why }) => (
        <button
          type="button"
          key={value}
          aria-pressed={props.now === value}
          aria-disabled={why ? true : undefined}
          className={why ? 'off' : ''}
          onClick={() => {
            if (why) live.note(why);
            else props.choose(value);
          }}
        >
          {text}
        </button>
      ))}
    </span>
  );
}

export function LinkRow({ label, value, to }: { label: ReactNode; value?: ReactNode; to: string }) {
  const { go } = useApp();
  return (
    <button type="button" className="line" onClick={() => go(to)}>
      <span>{label}</span>
      <span>{value}</span>
      <i className="chev" />
    </button>
  );
}
export const Mark = ({ level, word = true }: { level: 'warning' | 'caution'; word?: boolean | string }) => (
  <em className={`lvl ${level}`}>
    <Sign name={level} />
    {word === true ? readable(level) : word}
  </em>
);
/** A row with its name and the switch at its end: a press anywhere on the row turns it. `bare`: the switch alone, in a table. */
export function Switch({
  on,
  set,
  label,
  bare,
  why,
}: { on: boolean; set: (on: boolean) => void; label: string; bare?: boolean } & Dims) {
  const { live } = useApp();
  return (
    <button
      type="button"
      className={`switch ${why ? 'off' : ''}`}
      role="switch"
      aria-checked={on}
      aria-disabled={why ? true : undefined}
      aria-label={bare ? label : undefined}
      onClick={() => {
        if (why) live.note(why);
        else set(!on);
      }}
    >
      {!bare && <span>{label}</span>}
      <i />
    </button>
  );
}
