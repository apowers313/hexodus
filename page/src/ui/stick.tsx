// A joystick. Where the thumb lands is its middle, so a touch alone moves nothing; pushed farther is faster. It keeps its
// finger wherever that slides, and it says what it is pushed to; what follows from it is the matter of controls.ts.
import { useRef, useState } from 'react';
import { useApp, slow } from './app.ts';
import { ACTS, pointerOf, type StickName, STICKS } from './controls.ts';
import { useControls } from './groups.tsx';
import { ActSign } from './signs.tsx';

/** Pixels under the thumb within which nothing happens, on every joystick alike: a thumb rolls as it settles. */
export const DEAD = 11;
type Lock = '' | 'x' | 'y';
type Point = readonly [right: number, up: number];
interface Kind {
  /** one of its two things at a time: the way that the knob leaves the middle holds until it is back */
  split: boolean;
  lock: Lock;
  /** the part of its way at which up and down begin */
  least: number;
}
/** `dx` and `dy`: pixels from where the thumb landed, down is more; `way`: how far the knob goes. */
export function pushOf(dx: number, dy: number, way: number, { split, lock, least }: Kind) {
  const far = Math.hypot(dx, dy);
  const scale = 1 / Math.max(way, far);
  let [x, y] = [dx * scale, -dy * scale];
  if (split) {
    if (far < DEAD) lock = '';
    else lock ||= Math.abs(dx) >= Math.abs(dy) ? 'x' : 'y';
    if (lock === 'x') y = 0;
    if (lock === 'y') x = 0;
  }
  const over = (v: number, from: number) => {
    const dead = Math.min(0.6, Math.max(from, DEAD / way));
    return Math.abs(v) <= dead ? 0 : (v - Math.sign(v) * dead) / (1 - dead);
  };
  return { knob: [x, y] as Point, push: [over(x, 0), over(y, least)] as Point, lock };
}

const KINDS: Record<StickName, { name: string; small: boolean; split: boolean }> = {
  walk: { name: 'Walk', small: false, split: false },
  turn: { name: 'Turn, height', small: false, split: true },
  reach: { name: 'Arm: reach, turn', small: true, split: false },
  lift: { name: 'Arm: height, wrist', small: true, split: true },
};
const SIDES = ['up', 'down', 'left', 'right'] as const;
const MIDDLE: Point = [0, 0];

export function Stick({ stick }: { stick: StickName }) {
  const { view } = useApp();
  const [controls, { on, thumbs }] = useControls();
  const { name, small, split } = KINDS[stick];
  const ring = useRef<HTMLDivElement>(null);
  const finger = useRef<{ from: string; x: number; y: number; way: number; lock: Lock }>(undefined);
  const [drawn, setDrawn] = useState({ ring: MIDDLE, knob: MIDDLE });
  const held = thumbs.includes(stick);
  const acts = STICKS[stick];
  // one that no finger holds shows what the keys do
  const key = (id: string) => Number(on.includes(id));
  const knob = held ? drawn.knob : [key(acts.right) - key(acts.left), key(acts.up) - key(acts.down)];
  const at = held ? drawn.ring : MIDDLE;
  // the large knob goes 0.3 of its ring, the small one to its ring, so that both have a way of 36 or more
  const share = small ? 0.5 : 0.3;
  const goes = (v = 0) => `calc(var(${small ? '--ring2' : '--ring'}) * ${(v * share).toFixed(3)})`;
  return (
    <div
      role="group"
      aria-label={`${name} joystick`}
      className={`stick ${small ? 'small' : ''} ${held ? 'on' : ''} ${slow(view) ? 'off' : ''}`}
      data-stick={stick}
      onPointerDown={(e) => {
        const box = ring.current?.getBoundingClientRect();
        const from = pointerOf(e);
        if (!box || e.button || !controls.hold(stick, from)) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        finger.current = { from, x: e.clientX, y: e.clientY, way: box.width * share, lock: '' };
        // the ring is drawn where the thumb is, also where the edge of the window cuts it
        setDrawn({ ring: [e.clientX - box.left - box.width / 2, e.clientY - box.top - box.height / 2], knob: MIDDLE });
      }}
      onPointerMove={(e) => {
        const now = finger.current;
        if (now?.from !== pointerOf(e)) return;
        const pushed = pushOf(e.clientX - now.x, e.clientY - now.y, now.way, {
          split,
          lock: now.lock,
          least: split ? 0.35 : 0,
        });
        now.lock = pushed.lock;
        setDrawn((was) => ({ ...was, knob: pushed.knob }));
        controls.push(stick, now.from, ...pushed.push);
      }}
      onLostPointerCapture={(e) => controls.lift(pointerOf(e))}
    >
      <i className="reach" />
      <span className="name">{name}</span>
      <div className="ring" ref={ring} style={{ transform: `translate(${at[0]}px, ${at[1]}px)` }}>
        {SIDES.filter((side) => ACTS[acts[side]]).map((side) => (
          <span key={side} className={side}>
            <ActSign id={acts[side]} />
          </span>
        ))}
        <i className="knob" style={{ transform: `translate(${goes(knob[0])}, ${goes(-knob[1])})` }} />
      </div>
    </div>
  );
}
