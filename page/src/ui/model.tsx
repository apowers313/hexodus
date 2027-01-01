// The model on Home: robot3d.ts, with what this screen shows of it. A click opens a part.
import { useEffect, useEffectEvent, useMemo, useRef, useState } from 'react';
import { belongings, belongsTo, type Eye, type Model as Pose, notes, type Part } from '../robot/model.ts';
import { bodyUnknown } from '../robot/words.ts';
import { useApp } from './app.ts';
import { Button } from './buttons.tsx';
import type { ModelProps } from './model-box.tsx';
import { robot3d } from './robot3d.ts';
import type { Colors } from './scene.ts';

const COLORS: Record<keyof Colors, string> = {
  metal: 'metal2',
  servo: 'servo',
  bright: 'metal',
  dark: 'soft',
  lit: 'accent',
  line: 'metal-line',
  grid: 'metal-line',
  floor: 'panel',
  ground: 'ground',
  blank: 'panel',
  mark: 'amber',
  ghost: 'accent',
  ring: 'panel',
  halo: 'ink',
};
/** The colors of the page as they are now, light or dark. */
function colorsOf(el: HTMLElement): Colors {
  const of = (name: string) => {
    el.style.color = `var(--${name})`;
    const [r = 0, g = 0, b = 0] = (getComputedStyle(el).color.match(/[\d.]+/g) ?? []).map(Number);
    el.style.color = '';
    return [r / 255, g / 255, b / 255];
  };
  return Object.fromEntries(Object.entries(COLORS).map(([paint, name]) => [paint, of(name)])) as unknown as Colors;
}
const TURN = Math.PI / 6;
const CLOSER = 1.25;
const HALF = Math.PI; // more than there is: up or down to the end

export function Model({ shape, lit, setLit, fail }: ModelProps) {
  const app = useApp();
  const { info, state, view, go } = app;
  const host = useRef<HTMLDivElement>(null);
  const robot = useRef<ReturnType<typeof robot3d>>(undefined);
  const parts = useMemo(() => (shape ? belongings(info, shape) : new Map<string, never>()), [info, shape]);
  const [[model, eye], setDrawn] = useState<[Pose | undefined, Eye | undefined]>([undefined, undefined]);
  const [colors, setColors] = useState<Colors>();
  const high = !!eye && eye.above > 1;

  const of = (part: Part | undefined) => part && shape && belongsTo(parts, shape, part);
  const point = useEffectEvent((part: Part | undefined) => {
    setLit(of(part)?.part ?? '');
    return of(part)?.title;
  });
  const press = useEffectEvent((part: Part | undefined) => {
    const to = of(part)?.to;
    if (to) go(to);
  });
  const lost = useEffectEvent(fail);
  useEffect(() => {
    const el = host.current;
    if (!el) return;
    let made: ReturnType<typeof robot3d> | undefined;
    try {
      made = robot3d(el, {
        point: (part) => point(part),
        press: (part) => press(part),
        drawn: (...now) => setDrawn(now),
        lost: () => lost(),
      });
    } catch (error) {
      console.warn(error);
      lost();
      return;
    }
    robot.current = made;
    const paint = () => setColors(colorsOf(el));
    paint();
    // the computer may change to dark by itself in the evening
    const looks = ['(prefers-color-scheme: dark)', '(prefers-contrast: more)'].map((q) => matchMedia(q));
    for (const l of looks) l.addEventListener('change', paint);
    return () => {
      for (const l of looks) l.removeEventListener('change', paint);
      robot.current = undefined;
      made.end();
    };
  }, []);
  const paintOf = useMemo(
    () => (drawn: Part) => {
      const part = shape && belongsTo(parts, shape, drawn)?.part;
      if (part !== undefined && (part === lit || (lit === 'legs' && part.startsWith('leg-')))) return 'lit';
      if (drawn.look) return drawn.look;
      return part === 'camera' || part === 'lidar' ? 'dark' : 'metal';
    },
    [parts, shape, lit],
  );
  const now = bodyUnknown(view) ? undefined : state;
  useEffect(() => {
    if (colors) robot.current?.show({ info, shape, state: now, colors, paintOf });
  }, [info, shape, now, colors, paintOf]);

  return (
    <div className="modelbox">
      <div className="modelview">
        <div ref={host} />
        {!model && <p className="noscan">No data</p>}
      </div>
      {model && notes(info, model).map((note) => <p key={note}>{note}</p>)}
      <div className="two" role="group" aria-label="View of the model">
        <Button act={() => robot.current?.turn(TURN, 0)}>Rotate</Button>
        <Button act={() => robot.current?.turn(0, high ? -HALF : HALF)}>{high ? 'From the side' : 'From above'}</Button>
        <Button act={() => robot.current?.zoom(CLOSER)}>Zoom in</Button>
        <Button act={() => robot.current?.zoom(1 / CLOSER)}>Zoom out</Button>
        <Button act={() => robot.current?.reset()}>First view</Button>
      </div>
    </div>
  );
}
