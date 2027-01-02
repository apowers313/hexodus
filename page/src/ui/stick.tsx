// A joystick. Where the thumb lands is its middle, so a touch alone moves nothing; pushed farther is faster. It keeps its
// finger wherever that slides, and it says what it is pushed to; what follows from it is the matter of controls.ts.
import { useRef, useState } from 'react';
import { useApp, slow } from './app.ts';
import { pointerOf, type StickKind, type StickName } from './controls.ts';
import { useControls } from './groups.tsx';
import { ActSign, signOf } from './signs.tsx';

/** Pixels under the thumb within which nothing happens, on every joystick alike: a thumb rolls as it settles. */
export const DEAD = 11;
type Lock = '' | 'x' | 'y';
type Point = readonly [right: number, up: number];
type Kind = Pick<StickKind, 'split' | 'least'> & { lock: Lock };
/**
 * How far it is pushed beyond the middle where nothing happens, 0 to 1, becomes how fast: a twentieth as it begins, a quarter
 * with the knob half way, and the robot's full speed at the ring.
 */
export const curve = (far: number) => (far > 0 ? 0.05 + 0.95 * Math.min(1, far) ** 1.6 : 0);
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
  // each way begins for itself, so nearly straight is straight; how fast is a matter of how far in all
  const [right, up] = [over(x, least[0]), over(y, least[1])];
  const long = Math.hypot(right, up);
  const fast = long ? curve(split ? long : over(Math.hypot(x, y), 0)) / long : 0;
  return { knob: [x, y] as Point, push: [right * fast, up * fast] as Point, lock };
}

const SIDES = ['up', 'down', 'left', 'right'] as const;
const MIDDLE: Point = [0, 0];

export function Stick({ stick }: { stick: StickName }) {
  const { view } = useApp();
  const [controls, { on, thumbs, paces }] = useControls();
  const { name, small, split, least, acts, signs, says } = controls.sticks[stick];
  const off = slow(view) !== '' || Object.values(acts).every((id) => controls.blocked(id));
  const ring = useRef<HTMLDivElement>(null);
  const finger = useRef<{ from: string; x: number; y: number; way: number; lock: Lock }>(undefined);
  const [drawn, setDrawn] = useState({ ring: MIDDLE, knob: MIDDLE, push: MIDDLE });
  const held = thumbs.includes(stick);
  // one that no finger holds shows what the keys do
  const key = (id: string) => Number(on.includes(id) || on.includes(signOf(id)));
  const knob = held ? drawn.knob : [key(acts.right) - key(acts.left), key(acts.up) - key(acts.down)];
  const at = held ? drawn.ring : MIDDLE;
  const [right, up] = held ? drawn.push : MIDDLE;
  const side =
    right && up ? undefined : right ? (right > 0 ? 'right' : 'left') : up ? (up > 0 ? 'up' : 'down') : undefined;
  // the large knob goes 0.3 of its ring, the small one to its ring, so that both have a way of 36 or more
  const share = small ? 0.5 : 0.3;
  const goes = (v = 0) => `calc(var(${small ? '--ring2' : '--ring'}) * ${(v * share).toFixed(3)})`;
  return (
    <div
      role="group"
      aria-label={`${name} joystick`}
      className={`stick ${small ? 'small' : ''} ${held ? 'on' : ''} ${off ? 'off' : ''}`}
      data-stick={stick}
      onPointerDown={(e) => {
        const box = ring.current?.getBoundingClientRect();
        const from = pointerOf(e);
        if (!box || e.button || !controls.hold(stick, from)) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        finger.current = { from, x: e.clientX, y: e.clientY, way: box.width * share, lock: '' };
        // the ring is drawn where the thumb is, also where the edge of the window cuts it
        setDrawn({
          ring: [e.clientX - box.left - box.width / 2, e.clientY - box.top - box.height / 2],
          knob: MIDDLE,
          push: MIDDLE,
        });
      }}
      onPointerMove={(e) => {
        const now = finger.current;
        if (now?.from !== pointerOf(e)) return;
        const pushed = pushOf(e.clientX - now.x, e.clientY - now.y, now.way, {
          split,
          lock: now.lock,
          least,
        });
        now.lock = pushed.lock;
        setDrawn((was) => ({ ...was, knob: pushed.knob, push: pushed.push }));
        controls.push(stick, now.from, ...pushed.push);
      }}
      onLostPointerCapture={(e) => controls.lift(pointerOf(e))}
    >
      <i className="reach" />
      <span className="name">{(side && says?.[side]) ?? name}</span>
      <div
        className="ring"
        ref={ring}
        style={{ transform: `translate(${at[0]}px, ${at[1]}px)`, ['--pace' as never]: paces[stick] ?? 0 }}
      >
        {SIDES.map((side) => (
          <span key={side} className={side}>
            <ActSign id={(signs ?? acts)[side]} />
          </span>
        ))}
        <i className="knob" style={{ transform: `translate(${goes(knob[0])}, ${goes(-knob[1])})` }} />
      </div>
    </div>
  );
}
