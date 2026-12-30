// The kinds of button. A tap is a small rectangle, press-and-hold a pill with a ring, "moves while pressed" a dark ridged block.
import { type ReactNode, useEffect, useRef, useState } from 'react';
import type { Motion } from '../robot/live.ts';
import { readable } from '../robot/words.ts';
import { useApp } from './app.ts';
import { letGo, onLetGo, press, stepOnce } from './press.ts';
import { Sign } from './signs.tsx';

type Click = (el: HTMLButtonElement) => void;
interface Tap {
  children: ReactNode;
  act?: Click;
  look?: string;
  /** why it does nothing now: it is dimmed and says so when clicked */
  why?: string;
  busy?: boolean;
  submit?: boolean;
}
export function Button({ children, act, look = '', why, busy, submit }: Tap) {
  const { live } = useApp();
  const off = why !== undefined && why !== '';
  return (
    <button
      type={submit ? 'submit' : 'button'}
      className={`b ${look} ${off ? 'off' : ''} ${busy ? 'busy' : ''}`}
      aria-disabled={off || busy || undefined}
      onClick={(e) => {
        if (off || busy) {
          e.preventDefault();
          if (off) live.note(why);
        } else act?.(e.currentTarget);
      }}
    >
      {busy && <Sign name="spin" />}
      <b>{children}</b>
    </button>
  );
}
export function Open({ to, children, look }: { to: string; children: ReactNode; look?: string }) {
  const { go } = useApp();
  return (
    <Button act={() => go(to)} look={look}>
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
}: {
  children: string;
  act: () => void;
  ask: string;
  look?: string;
}) {
  const { confirm } = useApp();
  const [phase, setPhase] = useState<'' | 'holding' | 'short'>('');
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const at = useRef([0, 0]);
  const done = useRef(act);
  useEffect(() => {
    done.current = act;
  });
  const end = () => {
    if (timer.current === undefined) return;
    clearTimeout(timer.current);
    timer.current = undefined;
    setPhase('short');
    setTimeout(() => setPhase((now) => (now === 'short' ? '' : now)), 1600);
  };
  useEffect(() => {
    const off = onLetGo(end);
    return () => {
      off();
      clearTimeout(timer.current);
      timer.current = undefined;
    };
  }, []);
  return (
    <button
      type="button"
      className={`b hold ${look} ${phase}`}
      onPointerDown={(e) => {
        if (e.button || timer.current !== undefined) return;
        at.current = [e.clientX, e.clientY];
        setPhase('holding');
        timer.current = setTimeout(() => {
          timer.current = undefined;
          setPhase('');
          done.current();
        }, 1000);
      }}
      onPointerMove={(e) => {
        at.current = [e.clientX, e.clientY];
      }}
      onPointerLeave={(e) => {
        // a line that appears above pushes the button away from under a still hand: that is not letting go
        if (e.clientX !== at.current[0] || e.clientY !== at.current[1]) end();
      }}
      onClick={(e) => {
        if (e.detail === 0)
          confirm(e.currentTarget, { title: `${ask}?`, text: 'Keep hands away from the robot.', yes: ask }, act);
      }}
    >
      <i className="ringfill" />
      <b>{children}</b>
    </button>
  );
}

interface MoveProps {
  children: ReactNode;
  name: string;
  /** makes the motion at the moment of the press; `once` is a single bounded step */
  motion: (once: boolean) => Motion | undefined;
  /** kind of the motion while it lasts, to show the press */
  kind: string;
  why?: string;
  look?: string;
  shortcut?: string;
}
/** Moves the robot only while it is pressed; in Step mode one click is one step. */
export function Move({ children, name, motion, kind, why, look = '', shortcut }: MoveProps) {
  const { live, view, choices } = useApp();
  const step = choices.mode === 'step';
  const off = why !== undefined && why !== '';
  return (
    <button
      type="button"
      className={`mv ${look} ${off ? 'off' : ''} ${view.motion?.kind === kind && !view.motion.run ? 'pressed' : ''}`}
      aria-label={name}
      title={shortcut && name}
      aria-keyshortcuts={shortcut}
      aria-disabled={off || undefined}
      data-move={kind}
      onPointerDown={(e) => {
        if (!off && !step && !e.button && e.isPrimary) press(e.currentTarget, motion(false));
      }}
      onClick={(e) => {
        if (off) live.note(why);
        else if (step || e.detail === 0) stepOnce(motion(true));
      }}
    >
      {children}
    </button>
  );
}

interface Choice<T> {
  value: T;
  text: string;
  why?: string;
}
export function Seg<T extends string | number>(props: {
  list: Choice<T>[];
  now: T;
  choose: (value: T) => void;
  label: string;
}) {
  const { live } = useApp();
  return (
    <span className="seg" role="group" aria-label={props.label}>
      {props.list.map(({ value, text, why }) => (
        <button
          type="button"
          key={value}
          aria-pressed={props.now === value}
          aria-disabled={why ? true : undefined}
          className={why ? 'off' : ''}
          onClick={() => {
            letGo();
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

export const Row = ({ label, children }: { label: string; children: ReactNode }) => (
  <div className="line">
    <span>{label}</span>
    <span>{children}</span>
  </div>
);
export function LinkRow({ label, value, to }: { label: string; value?: ReactNode; to: string }) {
  const { go } = useApp();
  return (
    <button type="button" className="line" onClick={() => go(to)}>
      <span>{label}</span>
      <span>{value}</span>
      <i className="chev" />
    </button>
  );
}
export const Mark = ({ level, word = true }: { level: 'warning' | 'caution'; word?: boolean }) => (
  <em className={`lvl ${level}`}>
    <Sign name={level} />
    {word && readable(level)}
  </em>
);
export const Switch = ({ on, set, label }: { on: boolean; set: (on: boolean) => void; label: string }) => (
  <button
    type="button"
    className="switch"
    role="switch"
    aria-checked={on}
    aria-label={label}
    onClick={() => set(!on)}
  />
);
