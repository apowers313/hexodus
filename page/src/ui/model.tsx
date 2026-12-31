// The robot in three dimensions, as its joints are measured. It is only looked at: the mouse turns and enlarges it, a
// click opens a part, and no key does anything here, because keys drive the robot.
import { type PointerEvent, useEffect, useEffectEvent, useMemo, useRef, useState } from 'react';
import {
  belongings,
  belongsTo,
  type Eye,
  firstEye,
  looksOther,
  type Model as Pose,
  modelOf,
  nearer,
  notes,
  partAt,
  seenAt,
  turned,
} from '../robot/model.ts';
import { bodyUnknown } from '../robot/words.ts';
import { useApp } from './app.ts';
import { Button } from './buttons.tsx';
import type { ModelProps } from './model-box.tsx';
import { type Colors, draw, FRONT } from './scene.ts';

const COLORS = {
  metal: 'metal2',
  servo: 'servo',
  bright: 'metal',
  dark: 'soft',
  lit: 'accent',
  line: 'metal-line',
  floor: 'panel',
  ground: 'ground',
};
/** The colors of the page as they are now, light or dark. */
function colorsOf(el: HTMLElement): Colors {
  const of = (name: string) => {
    el.style.color = `var(--${name})`;
    const [r = 0, g = 0, b = 0] = (getComputedStyle(el).color.match(/[\d.]+/g) ?? []).map(Number);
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
  const stage = useRef<HTMLDivElement>(null);
  const picture = useRef<ReturnType<typeof draw>>(undefined);
  const drag = useRef<{ by: number; x: number; y: number; far: boolean } | null>(null);
  const parts = useMemo(() => (shape ? belongings(info, shape) : new Map<string, never>()), [info, shape]);
  const [wide, setWide] = useState(0); // as many times as high; 0 before it is known
  const [own, setOwn] = useState<Eye>();
  const [over, setOver] = useState<string>();
  const [dragged, setDragged] = useState(false);

  // what is drawn stays until something looks different: servos and tilt sensor flutter a little all the time
  const now = !shape || !state || bodyUnknown(view) ? undefined : modelOf(info, shape, state);
  const [model, setModel] = useState<Pose | undefined>(now);
  if (looksOther(model, now)) setModel(now);
  // the first view fits the robot as it was when the model was opened, and does not follow a robot that stands up
  const [first, setFirst] = useState<Eye>();
  if (!first && model && wide) setFirst(firstEye(model, wide));
  const eye = own ?? first;
  const high = !!eye && eye.above > 1;

  const [colors, setColors] = useState<Colors>();
  const lost = useEffectEvent(fail);
  useEffect(() => {
    const el = stage.current;
    if (!el) return;
    let made: ReturnType<typeof draw> | undefined;
    try {
      made = draw(el, () => lost());
    } catch (error) {
      console.warn(error);
      lost();
      return;
    }
    picture.current = made;
    const paint = () => setColors(colorsOf(el));
    paint();
    const watch = new ResizeObserver(() => {
      if (el.clientHeight) setWide(el.clientWidth / el.clientHeight);
    });
    watch.observe(el);
    // the computer may change to dark by itself in the evening
    const looks = ['(prefers-color-scheme: dark)', '(prefers-contrast: more)'].map((q) => matchMedia(q));
    for (const l of looks) l.addEventListener('change', paint);
    return () => {
      watch.disconnect();
      for (const l of looks) l.removeEventListener('change', paint);
      picture.current = undefined;
      made.end();
    };
  }, []);
  useEffect(() => {
    if (!model || !eye || !colors) return;
    picture.current?.show({
      model, eye, colors,
      paintOf: (drawn) => {
        const part = shape && belongsTo(parts, shape, drawn)?.part;
        if (part !== undefined && (part === lit || (lit === 'legs' && part.startsWith('leg-')))) return 'lit';
        if (drawn.look) return drawn.look;
        return part === 'camera' || part === 'lidar' ? 'dark' : 'metal';
      },
    });
  }, [model, eye, colors, parts, shape, lit]); // prettier-ignore

  const look = (change: (eye: Eye, first: Eye) => Eye) =>
    setOwn((old) => (first ? change(old ?? first, first) : undefined));
  const wheel = useEffectEvent((e: WheelEvent) => {
    if (e.ctrlKey) return; // the browser's own zoom
    e.preventDefault();
    look((eye, first) => nearer(eye, Math.exp(-Math.max(-100, Math.min(100, e.deltaY)) / 500), first));
  });
  useEffect(() => {
    const el = stage.current;
    const turn = (e: WheelEvent) => wheel(e);
    el?.addEventListener('wheel', turn, { passive: false }); // React's own listener may not hold the page still
    return () => el?.removeEventListener('wheel', turn);
  }, []);

  const under = (e: PointerEvent) => {
    const r = e.currentTarget.getBoundingClientRect();
    const at = [(2 * (e.clientX - r.left)) / r.width - 1, 1 - (2 * (e.clientY - r.top)) / r.height] as const;
    const part = model && eye && partAt(model, eye, wide, at);
    return part && shape && belongsTo(parts, shape, part);
  };
  const point = (part: ReturnType<typeof under>) => {
    if (part?.title === over) return;
    setOver(part?.title);
    setLit(part?.part ?? '');
  };
  const move = (e: PointerEvent) => {
    const from = drag.current;
    if (from && from.by !== e.pointerId) return;
    if (!from) {
      point(under(e));
      return;
    }
    const [dx, dy] = [e.clientX - from.x, e.clientY - from.y];
    if (!from.far && Math.hypot(dx, dy) < 5) return; // a click with a hand that trembles
    drag.current = { ...from, x: e.clientX, y: e.clientY, far: true };
    setDragged(true);
    look((eye) => turned(eye, -dx / 120, dy / 120));
  };
  const end = (e: PointerEvent, click: boolean) => {
    const from = drag.current;
    if (from?.by !== e.pointerId) return;
    drag.current = null;
    setDragged(false);
    const part = click && !from.far ? under(e) : undefined;
    if (part) go(part.to);
  };
  const front = model?.floor && eye ? seenAt(eye, wide, [FRONT, 0, 0]) : undefined;
  const inside = front && Math.max(...front.map(Math.abs)) < 0.96;
  return (
    <div className="modelbox">
      <div className="modelview">
        <div
          ref={stage}
          hidden={!model}
          role="img"
          aria-label="The robot in three dimensions, as it is now"
          title={dragged ? undefined : over}
          className={`stage ${dragged ? 'dragged' : over ? 'over' : ''}`}
          onPointerDown={(e) => {
            if (e.button || (drag.current && drag.current.by !== e.pointerId)) return;
            e.currentTarget.setPointerCapture(e.pointerId);
            drag.current = { by: e.pointerId, x: e.clientX, y: e.clientY, far: false };
          }}
          onPointerMove={move}
          onPointerUp={(e) => end(e, true)}
          onPointerCancel={(e) => end(e, false)}
          onPointerLeave={() => point(undefined)}
        />
        {inside && (
          <span className="ahead" style={{ left: `${50 + 50 * front[0]}%`, top: `${50 - 50 * front[1]}%` }}>
            Front
          </span>
        )}
        {!model && <p className="noscan">No data</p>}
      </div>
      {model && notes(info, model).map((note) => <p key={note}>{note}</p>)}
      <div className="two" role="group" aria-label="View of the model">
        <Button act={() => look((eye) => turned(eye, TURN, 0))}>Rotate</Button>
        <Button act={() => look((eye) => turned(eye, 0, high ? -HALF : HALF))}>
          {high ? 'From the side' : 'From above'}
        </Button>
        <Button act={() => look((eye, first) => nearer(eye, CLOSER, first))}>Zoom in</Button>
        <Button act={() => look((eye, first) => nearer(eye, 1 / CLOSER, first))}>Zoom out</Button>
        <Button
          act={() => {
            setOwn(undefined);
            if (model) setFirst(firstEye(model, wide));
          }}
        >
          First view
        </Button>
      </div>
    </div>
  );
}
