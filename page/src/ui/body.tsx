// The robot from above, front up, drawn from its description. Units are millimeters.
import { type KeyboardEvent, useRef, useState } from 'react';
import type { RobotInfo } from '../contract/http.ts';
import { place } from '../robot/shape.ts';
import { type Fault, lost, upper } from '../robot/words.ts';
import { useApp } from './app.ts';
import { Mark } from './buttons.tsx';

const FOOT = 130;
const SERVOS = [0, 45, 113];
/** Where the drawing begins and how large it is; the parts with a name are placed for this size. */
const BOX = [-250, -172, 500, 344] as const;
const HIT: Record<string, [number, number, number, number]> = {
  'left-front': [-250, -172, 184, 112], 'left-middle': [-250, -52, 168, 104], 'left-rear': [-250, 60, 184, 112],
  'right-front': [66, -172, 184, 112], 'right-middle': [84, -52, 166, 104], 'right-rear': [66, 60, 184, 112],
  lidar: [-58, -172, 116, 88], limb: [-58, -80, 116, 112], camera: [-58, 38, 116, 74],
}; // prettier-ignore

interface Leg {
  slot: string;
  title: string;
  joints: string[];
  x: number;
  y: number;
  angle: number;
}
/** Millimeters of the drawing for a meter of the robot: a small or a large robot fills the same place. */
function scaleOf(info: RobotInfo): number {
  const far = Math.max(0.01, ...info.outline.map(([x]) => Math.abs(x)));
  return 111 / far;
}
export function legsOf(info: RobotInfo, k = scaleOf(info)): Leg[] {
  const front = Math.max(...info.legs.map((l) => Math.abs(l.hip_at[0])), 0.001);
  return info.legs.map((leg) => {
    const [ahead, left] = leg.hip_at;
    const row = ahead > front / 3 ? 'front' : ahead < -front / 3 ? 'rear' : 'middle';
    // a leg stands half as far from sideways as its hip does
    const out = (Math.atan2(ahead, Math.abs(left)) / 2) * (180 / Math.PI);
    return {
      slot: `${left > 0 ? 'left' : 'right'}-${row}`,
      title: leg.title,
      joints: leg.joints,
      x: -left * k,
      y: -ahead * k,
      angle: left > 0 ? 180 + out : -out,
    };
  });
}
export const outlinePath = (info: RobotInfo, k = scaleOf(info)) =>
  `M${info.outline.map(([x, y]) => `${(-y * k).toFixed(1)} ${(-x * k).toFixed(1)}`).join('L')}Z`;

const Servo = ({ x, look }: { x: number; look: string }) => (
  <g className={`sv ${look}`}>
    <rect x={x - 13} y={-9.5} width={27} height={19} rx={2.5} />
    <circle cx={x} cy={0} r={5} />
  </g>
);

export interface Marks {
  /** level by the name of the joint */
  bad?: Map<string, Fault['level']>;
  on?: (joint: string) => boolean;
  selected?: string;
  lit?: string;
}
export function BodyDrawing({
  info,
  bad,
  on,
  selected,
  lit = '',
  here,
}: { info: RobotInfo; here?: [number, number] } & Marks) {
  const legs = legsOf(info);
  const limb = info.joints.filter((j) => j.direct);
  const scanner = info.sensors.some((s) => s.kinds.includes('scan'));
  const camera = info.sensors.some((s) => s.kinds.includes('color'));
  const look = (joint: string | undefined) =>
    joint === undefined
      ? ''
      : `${on?.(joint) ? 'on' : ''} ${bad?.has(joint) ? `bad ${bad.get(joint) ?? ''}` : ''} ${selected === joint ? 'sel' : ''}`;
  const isLit = (part: string) => (lit === part || (lit === 'legs' && part.includes('-')) ? 'lit' : '');
  return (
    <svg className="body" viewBox={here ? '-108 -118 216 236' : BOX.join(' ')} aria-hidden="true">
      {legs.map((leg) => (
        <g
          key={leg.slot}
          className={`part leg ${isLit(leg.slot)}`}
          transform={`translate(${leg.x} ${leg.y}) rotate(${leg.angle})`}
        >
          <circle className="foot" cx={FOOT} cy={0} r={8} />
          <path className="link" d="M4-6 H42 V6 H4Z M46-7.5 L112-5 V5 L46 7.5Z" />
          {SERVOS.slice(0, leg.joints.length).map((x, i) => (
            <Servo key={x} x={x} look={look(leg.joints[i])} />
          ))}
        </g>
      ))}
      <path className="deck" d={outlinePath(info)} />
      <rect className="plate" x={-38} y={16} width={76} height={86} rx={4} />
      <path className="vents" d="M-31 72h15M16 72h15M-31 80h15M16 80h15M-31 88h15M16 88h15" />
      <g className="holes">
        {[
          [-35, -103],
          [35, -103],
          [-36, -40],
          [36, -40],
          [-60, 0],
          [60, 0],
          [-46, 40],
          [46, 40],
        ].map(([x, y]) => (
          <circle key={`${x} ${y}`} className="hole" cx={x} cy={y} r={2.2} />
        ))}
      </g>
      {scanner && (
        <g className={`part ${isLit('lidar')}`}>
          <circle className="lid" cx={0} cy={-88} r={19} />
          <circle className="lid2" cx={0} cy={-88} r={12} />
          <path className="tick" d="M0-107v8" />
        </g>
      )}
      {limb.length > 0 && (
        <g className={`part ${isLit('limb')}`}>
          <circle className="turn" cx={0} cy={-50} r={25} />
          <path className="link" d="M-9-50h18l-2 52h-14z M-7 2h14l-1 42h-12z" />
          <g transform="translate(0 -50) rotate(90)">
            {[0, 50, 86].map((x, i) => (
              <Servo
                key={x}
                x={x}
                look={limb
                  .filter((_, k) => Math.min(2, k >> 1) === i)
                  .map((j) => look(j.name))
                  .join(' ')}
              />
            ))}
          </g>
          <path className="jaw" d="M-5 76 L-15 86 L-9 108 L-5 107 L-8 88 L0 80 L8 88 L5 107 L9 108 L15 86 L5 76Z" />
        </g>
      )}
      {camera && (
        <g className={`part ${isLit('camera')}`}>
          <rect className="cbody" x={-32} y={50} width={64} height={19} rx={5} />
          <circle className="lens" cx={-20} cy={59.5} r={5} />
          <circle className="lens" cx={0} cy={59.5} r={3.4} />
          <circle className="lens" cx={20} cy={59.5} r={5} />
        </g>
      )}
      {here && <circle className="here" cx={-here[1] * scaleOf(info)} cy={-here[0] * scaleOf(info)} r={15} />}
    </svg>
  );
}
/** Where a button of the robot is: in words, and on the robot from above when its place is known. */
export function Where({ info, button }: { info: RobotInfo; button: 'stop_button' | 'clear_button' }) {
  const here = info.places?.[button];
  if (!here) return null;
  return (
    <figure className="where">
      <BodyDrawing info={info} here={here} />
      <figcaption>Front is up</figcaption>
    </figure>
  );
}

const pc = (v: number, of: number) => `${((v / of) * 100).toFixed(2)}%`;

/** The drawing with one real button for each part. The arrow keys move from part to part. */
export function BodyPicture({
  selected,
  lit,
  setLit,
}: {
  selected?: string;
  lit?: string;
  setLit?: (part: string) => void;
}) {
  const { info, state, view, faultList, go } = useApp();
  const [at, setAt] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const bad = new Map<string, Fault['level']>();
  for (const f of [...faultList].reverse()) for (const p of f.parts) bad.set(p, f.level);
  const worst = (parts: string[]) => {
    const levels = parts.flatMap((p) => bad.get(p) ?? []);
    return levels.includes('warning') ? 'warning' : levels[0];
  };
  const limb = info.joints.filter((j) => j.direct).map((j) => j.name);
  const camera = info.sensors.find((s) => s.kinds.includes('color'));
  const scanner = info.sensors.find((s) => s.kinds.includes('scan'));
  const parts = [
    ...legsOf(info).map((l) => ({ id: l.slot, name: l.title, spoken: `${l.title} leg`, to: `/legs/${l.joints.find((j) => bad.has(j)) ?? l.joints[Math.min(1, l.joints.length - 1)] ?? ''}`, level: worst(l.joints) })),
    ...(scanner ? [{ id: 'lidar', name: scanner.title, spoken: scanner.title, to: '/lidar', level: worst([scanner.name]) }] : []),
    ...(limb.length ? [{ id: 'limb', name: 'Limb', spoken: 'Limb', to: '/limb', level: worst(limb) }] : []),
    ...(camera ? [{ id: 'camera', name: camera.title, spoken: camera.title, to: '/camera', level: worst([camera.name]) }] : []),
  ]; // prettier-ignore
  // the names of the parts on the deck stand beside it
  const edge = Math.max(...info.outline.map(([, y]) => Math.abs(y))) * scaleOf(info) + 6;
  const on = (joint: string) => !lost(view) && state?.holding[info.joints.findIndex((j) => j.name === joint)] === true;
  const move = (e: KeyboardEvent) => {
    if (!e.key.startsWith('Arrow')) return;
    e.preventDefault();
    const next = (at + (/Down|Right/.test(e.key) ? 1 : parts.length - 1)) % parts.length;
    setAt(next);
    box.current?.querySelectorAll<HTMLElement>('.hit')[next]?.focus();
  };
  return (
    <div
      className="bodybox"
      role="group"
      aria-label="The robot from above. Arrow keys move from part to part."
      ref={box}
      onKeyDown={move}
    >
      <BodyDrawing info={info} bad={bad} on={on} selected={selected} lit={lit} />
      <svg className="body leaders" viewBox={BOX.join(' ')} aria-hidden="true">
        {limb.length > 0 && <path d={`M27-50H${edge}`} />}
        {camera && <path d={`M34 60H${edge}`} />}
      </svg>
      {parts.map(({ id, name, spoken, to, level }, i) => {
        const [x, y, w, h] = HIT[id] ?? [0, 0, 0, 0];
        return (
          <button
            type="button"
            key={id}
            className={`hit h-${id}`}
            tabIndex={i === at ? 0 : -1}
            aria-label={`${spoken}${level ? `, ${upper(level)}` : ''}`}
            style={{
              left: pc(x - BOX[0], BOX[2]),
              top: pc(y - BOX[1], BOX[3]),
              width: pc(w, BOX[2]),
              height: pc(h, BOX[3]),
            }}
            onClick={() => go(to)}
            onFocus={() => {
              setAt(i);
              setLit?.(id);
            }}
            onBlur={() => setLit?.('')}
            onPointerEnter={() => setLit?.(id)}
            onPointerLeave={() => setLit?.('')}
          >
            <span className="lab" style={id === 'limb' || id === 'camera' ? { left: pc(edge + 4 - x, w) } : undefined}>
              {name}
              {level && <Mark level={level} word={false} />}
            </span>
          </button>
        );
      })}
    </div>
  );
}

// ---------------------------------------------------------------- the limb from the side, front at the right

export function LimbDrawing({ angles, target }: { angles: Record<string, number>; target?: string }) {
  const { info, shape } = useApp();
  if (!shape) return null;
  const limb = info.joints.filter((j) => j.direct);
  const links = (at: Record<string, number>) => {
    const places = place(shape, at);
    const chain = limb.flatMap((j) => places.get(shape.joints.find((s) => s.name === j.name)?.child ?? '') ?? []);
    return { places, chain };
  };
  const { places, chain } = links(angles);
  const grip = limb.find((j) => j.opening);
  const [closed, open] = grip?.opening ?? [0, 1];
  const part = grip ? ((angles[grip.name] ?? closed) - closed) / (open - closed) : 0;
  const px = (v: readonly [number, number, number]) => [v[0] * 1000, -v[2] * 1000] as const;
  const line = (list: { at: [number, number, number] }[]) =>
    'M' +
    list
      .map((p) =>
        px(p.at)
          .map((k) => k.toFixed(1))
          .join(' '),
      )
      .join('L');
  const ghost = target === undefined ? [] : links({ ...angles, ...info.poses[target] }).chain;
  const eye = places.get(info.sensors.find((s) => s.kinds.includes('color'))?.frame ?? '');
  const holds =
    eye &&
    chain.slice(0, -1).reduce((best, p) => {
      const far = (q: typeof p) => Math.hypot(q.at[0] - eye.at[0], q.at[2] - eye.at[2]);
      return far(p) < far(best) ? p : best;
    });
  const floor = Math.min(-0.05, ...[...places.values()].map((p) => p.at[2]));
  const legs = info.legs
    .filter((l) => l.hip_at[1] > 0)
    .map((leg) => {
      const joints = leg.joints.flatMap((n) => shape.joints.find((s) => s.name === n) ?? []);
      const foot = shape.joints.find((s) => s.parent === joints.at(-1)?.child);
      return [...joints, ...(foot ? [foot] : [])].flatMap((j) => places.get(j.child) ?? []);
    });
  const back = Math.min(...info.outline.map(([x]) => x)) * 1000;
  const front = Math.max(...info.outline.map(([x]) => x)) * 1000;
  // tall enough for the pose, and never narrower than the robot
  const top = Math.max(170, ...[...chain, ...ghost].map((p) => p.at[2] * 1000 + 60));
  const height = top + -floor * 1000 + 16;
  const width = height * 1.92;
  const last = chain[(grip ? limb.indexOf(grip) : limb.length) - 1] ?? chain.at(-1);
  const before = chain.at(-3);
  const lean =
    last && before ? (Math.atan2(-(last.at[2] - before.at[2]), last.at[0] - before.at[0]) * 180) / Math.PI : 0;
  const g = 3 + part * 16;
  return (
    <svg
      viewBox={`${(-width * 0.44).toFixed(0)} ${(-top).toFixed(0)} ${width.toFixed(0)} ${height.toFixed(0)}`}
      role="img"
      aria-label="The limb from the side"
    >
      <path className="ground" d={`M-900 ${-floor * 1000 + 2}H900`} />
      {legs.map((leg, i) => (
        <path key={i} className="legline" d={line(leg)} />
      ))}
      <rect
        x={back}
        y={-14}
        width={front - back}
        height={28}
        rx={6}
        fill="var(--metal2)"
        stroke="var(--metal-line)"
        strokeWidth={2}
      />
      {chain[0] && (
        <rect
          x={px(chain[0].at)[0] - 16}
          y={px(chain[0].at)[1]}
          width={32}
          height={Math.max(0, -14 - px(chain[0].at)[1])}
          fill="var(--metal-line)"
        />
      )}
      <text x={width * 0.5} y={-floor * 1000 - 10} textAnchor="end" style={{ fontSize: height * 0.05 }}>
        Front
      </text>
      {ghost.length > 0 && (
        <g className="ghost">
          <path d={line(ghost)} />
        </g>
      )}
      <g className="arm">
        {eye && holds && <path className="legline" d={line([holds, eye])} />}
        <path className="bone" d={line(chain.slice(0, -1))} />
        <path className="bone2" d={line(chain.slice(0, -1))} />
        {chain.slice(0, -2).map((p, i) => (
          <circle key={i} cx={px(p.at)[0]} cy={px(p.at)[1]} r={7} />
        ))}
        {last && (
          <g transform={`translate(${px(last.at).join(' ')}) rotate(${lean.toFixed(1)})`}>
            <path className="grip" d={`M0 0L10 ${-g}H30M0 0L10 ${g}H30`} />
          </g>
        )}
        {eye && (
          <rect
            className="eye"
            x={px(eye.at)[0] - 12}
            y={px(eye.at)[1] - 6}
            width={24}
            height={14}
            rx={3}
            transform={`rotate(${lean.toFixed(1)} ${px(eye.at).join(' ')})`}
          />
        )}
      </g>
    </svg>
  );
}
