// The two drawings of the robot: from above, front up, and its arm from the side. Every servo is a circle with its
// number at the place of its joint. A picture is a drawing with a real button on each part.
import { type KeyboardEvent, type MouseEvent, type ReactNode, useRef, useState } from 'react';
import type { RobotInfo } from '../contract/http.ts';
import { armSide, type Dot, fromAbove, type Spot } from '../robot/drawing.ts';
import { direction } from '../robot/sensors.ts';
import { type Fault, jointOf, linkOf, lost, servoOf, upper } from '../robot/words.ts';
import { type App, useApp } from './app.ts';
import { Mark } from './buttons.tsx';

type Box = readonly [x: number, y: number, width: number, height: number];
/** The drawing from above. The robot fills it, whatever its size; the ROSpider has about one unit for a millimeter. */
const BOX: Box = [-250, -206, 500, 412];
const FILLS = [203, 188] as const; // from the middle to the farthest foot, sideways and ahead
const R = 13; // of a servo from above

const cornersOf = (info: RobotInfo): Dot[] => info.outline.map(([x, y]) => [-y, -x]);
const path = (dots: Dot[]) => `M${dots.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join('L')}`;
export const outlinePath = (info: RobotInfo, k: number) => `${path(cornersOf(info).map(([x, y]) => [x * k, y * k]))}Z`;

/** Everything of the robot from above, in units of the drawing. */
function useAbove(info: RobotInfo) {
  const { shape } = useApp();
  const found = shape && fromAbove(info, shape);
  const dots = [...cornersOf(info), ...(found?.legs.map((l) => l.foot) ?? [])];
  const most = (i: 0 | 1) => Math.max(0.01, ...dots.map((d) => Math.abs(d[i])));
  const k = Math.min(FILLS[0] / most(0), FILLS[1] / most(1));
  const at = ([x, y]: Dot): Dot => [x * k, y * k];
  const spots = (list: Spot[] = []) => list.map((s) => ({ ...s, at: at(s.at) }));
  return {
    k,
    edge: Math.max(...cornersOf(info).map(([x]) => x)) * k,
    legs: (found?.legs ?? []).map((l) => ({ ...l, foot: at(l.foot), spots: spots(l.spots) })),
    arm: spots(found?.arm),
    tip: found?.tip && at(found.tip),
    camera: found?.camera && at(found.camera),
    scanner: found?.scanner && at(found.scanner),
  };
}

// ---------------------------------------------------------------- one servo

/** How a servo looks when a drawing shows something of its own, for example temperatures, in place of motors and faults. */
export interface Look {
  /** of the circle; left out: dashed, there is no value */
  color?: string;
  /** beside it */
  text?: string;
  /** what a screen reader says after the name of the servo */
  spoken?: string;
  /** puts the text on the sign of this level */
  level?: Fault['level'];
}
export interface Marks {
  /** level by the name of the joint */
  bad?: Map<string, Fault['level']>;
  on?: (joint: string) => boolean;
  selected?: string;
  lit?: string;
  /** by the name of the joint. The drawing from above then shows the legs without arm and camera */
  looks?: Map<string, Look>;
}
function classOf(joint: string, { bad, on, selected, looks }: Marks): string {
  const own = looks && (looks.get(joint)?.color ? 'colored' : 'unknown');
  const level = bad?.get(joint);
  return `sv ${own ?? `${on?.(joint) ? 'on' : ''} ${level ? `bad ${level}` : ''}`} ${selected === joint ? 'sel' : ''}`;
}
/** The servos of a leg or of the arm, one after the other. `r`: of a circle. `down`: texts stand below a straight leg. */
function Servos({ spots, r, down = false, ...marks }: { spots: Spot[]; r: number; down?: boolean } & Marks) {
  const { info } = useApp();
  const mean = (i: 0 | 1) => spots.reduce((sum, s) => sum + s.at[i], 0) / spots.length;
  const [mx, my] = [mean(0), mean(1)];
  return spots.map(({ joint, at: [x, y] }, i) => {
    const look = marks.looks?.get(joint);
    // a text stands at right angles to the part, on the outer side where it bends
    const [ax, ay] = spots[i - 1]?.at ?? [x, y];
    const [bx, by] = spots[i + 1]?.at ?? [x, y];
    const long = Math.hypot(by - ay, bx - ax) || 1;
    const [nx, ny] = [(by - ay) / long, (ax - bx) / long];
    const out = nx * (x - mx) + ny * (y - my);
    const straight = (Math.abs(ny) > 0.1 ? ny : -nx) > 0 === down ? 1 : -1;
    const away = 2.1 * r * (Math.abs(out) > r / 2 ? Math.sign(out) : straight);
    return (
      <g
        key={joint}
        className={classOf(joint, marks)}
        transform={`translate(${x.toFixed(1)} ${y.toFixed(1)}) scale(${(r / R).toFixed(3)})`}
      >
        <circle className="disc" r={R} style={look?.color ? { fill: look.color } : undefined} />
        {joint === marks.selected && <circle className="ring" r={R + 4} />}
        <text y={5} textAnchor="middle">
          {jointOf(info, joint)?.servo}
        </text>
        {look?.text && (
          <g
            className={`said ${look.level ?? ''}`}
            transform={`translate(${((nx * away * R) / r).toFixed(1)} ${((ny * away * R) / r).toFixed(1)})`}
          >
            {look.level && <path d={look.level === 'warning' ? 'M0-19 L22 12 H-22Z' : 'M0-17 L19 0 L0 17 L-19 0Z'} />}
            <text y={5} textAnchor="middle">
              {look.text}
            </text>
          </g>
        )}
      </g>
    );
  });
}
/** The hand between the wrist and its tip, with the jaws `half` apart from the middle. */
function Hand({ from: [x, y], to, half }: { from: Dot; to: Dot; half: number }) {
  const long = Math.hypot(to[0] - x, to[1] - y);
  const turn = (Math.atan2(to[1] - y, to[0] - x) * 180) / Math.PI;
  const palm = long * 0.4;
  const jaw = (side: 1 | -1) => `M${palm} 0L${palm} ${side * half}H${long}`;
  return (
    <path
      className="jaws"
      d={`M0 0H${palm}${jaw(1)}${jaw(-1)}`}
      transform={`translate(${x.toFixed(1)} ${y.toFixed(1)}) rotate(${turn.toFixed(1)})`}
    />
  );
}

// ---------------------------------------------------------------- from above

export function BodyDrawing({ info, here, ...marks }: { info: RobotInfo; here?: [number, number] } & Marks) {
  const { k, legs, arm, tip, camera, scanner } = useAbove(info);
  const { lit = '', bad, looks } = marks;
  const whole = !looks;
  const isLit = (part: string) => (lit === part || (lit === 'legs' && part.includes('-')) ? 'lit' : '');
  const bones = arm.filter((s) => !jointOf(info, s.joint)?.opening);
  const [base, wrist] = [bones[0]?.at, bones.at(-1)?.at];
  const levels = arm.flatMap((s) => bad?.get(s.joint) ?? []);
  const armLevel = levels.includes('warning') ? 'bad warning' : levels.length ? 'bad' : '';
  return (
    <svg className="body" viewBox={here ? '-128 -134 256 268' : BOX.join(' ')} aria-hidden="true">
      {legs.map(({ slot, spots, foot }) => (
        <g key={slot} className={`part leg ${isLit(slot)}`}>
          <path className="bone" d={path([...spots.map((s) => s.at), foot])} />
          <path className="bone2" d={path([...spots.map((s) => s.at), foot])} />
          <circle className="foot" cx={foot[0]} cy={foot[1]} r={12} />
        </g>
      ))}
      <path className="deck" d={outlinePath(info, k)} />
      {scanner && (
        <g className={`part ${isLit('lidar')}`} transform={`translate(${scanner.join(' ')})`}>
          <circle className="lid" r={19} />
          <circle className="lid2" r={12} />
        </g>
      )}
      {whole && base && wrist && (
        <g className={`part ${isLit('limb')}`}>
          {/* From above its servos lie over each other, so they are drawn from the side only. */}
          <circle className={`turn ${armLevel}`} cx={base[0]} cy={base[1]} r={25} />
          {tip && <Hand from={wrist} to={tip} half={15} />}
          <path className="bone" d={path(bones.map((s) => s.at))} />
          <path className="bone2" d={path(bones.map((s) => s.at))} />
        </g>
      )}
      {whole && camera && (
        <g className={`part ${isLit('camera')}`} transform={`translate(${camera.join(' ')})`}>
          <rect className="cbody" x={-38} y={-9.5} width={76} height={19} rx={5} />
          <circle className="lens" cx={-24} r={5} />
          <circle className="lens" r={3.4} />
          <circle className="lens" cx={24} r={5} />
        </g>
      )}
      {/* above the deck: the hips sit partly under it */}
      {!here &&
        legs.map(({ slot, spots }) => (
          <Servos key={slot} spots={spots} r={R} down={slot.endsWith('rear')} {...marks} />
        ))}
      {here && <circle className="here" cx={-here[1] * k} cy={-here[0] * k} r={15} />}
    </svg>
  );
}
/** Where the robot's own stop button is, on the robot from above, when its place is known. */
export function Where({ info }: { info: RobotInfo }) {
  const here = info.places?.stop_button;
  if (!here) return null;
  return (
    <figure className="where">
      <BodyDrawing info={info} here={here} />
      <figcaption>Front is up</figcaption>
    </figure>
  );
}

// ---------------------------------------------------------------- the arm from the side

const R_ARM = 14; // of a servo, millimeters
const mm = ([x, y]: Dot): Dot => [x * 1000, y * 1000];
export function LimbDrawing({ angles, target, ...marks }: { angles: Record<string, number>; target?: string } & Marks) {
  const { info, shape } = useApp();
  if (!shape) return null;
  const { places, spots, tip, heading, flat, box } = armSide(info, shape, angles);
  const servos = spots.map((s) => ({ ...s, at: mm(s.at) }));
  const bones = servos.filter((s) => !jointOf(info, s.joint)?.opening).map((s) => s.at);
  const ghost = target === undefined ? undefined : armSide(info, shape, { ...angles, ...info.poses[target] });
  const grip = info.joints.find((j) => j.direct && j.opening);
  const [closed, open] = grip?.opening ?? [0, 1];
  const part = grip ? ((angles[grip.name] ?? closed) - closed) / (open - closed) : 0;
  const eyeAt = places.get(info.sensors.find((s) => s.kinds.includes('color'))?.frame ?? '');
  const eye = eyeAt && mm(flat(eyeAt.at));
  const far = (a: Dot, b: Dot) => Math.hypot(a[0] - b[0], a[1] - b[1]);
  const holds = eye && [...bones].sort((a, b) => far(a, eye) - far(b, eye))[0];
  const wrist = bones.at(-1);
  const end = tip && mm(tip);
  const lean = wrist && end ? (Math.atan2(end[1] - wrist[1], end[0] - wrist[0]) * 180) / Math.PI : 0;
  const legs = info.legs.map((leg) => {
    const joints = leg.joints.flatMap((n) => shape.joints.find((s) => s.name === n) ?? []);
    const foot = shape.joints.find((s) => s.parent === joints.at(-1)?.child);
    return [...joints, ...(foot ? [foot] : [])].flatMap((j) => {
      const found = places.get(j.child);
      return found ? [mm(flat(found.at))] : [];
    });
  });
  const ground = Math.max(16, ...[...places.values()].map((p) => -p.at[2] * 1000));
  const deck = info.outline.map(([x, y]) => flat([x, y, 0])[0] * 1000);
  const [back, front] = [Math.min(...deck), Math.max(...deck)];
  const foot = bones[0];
  const [x, y, w, h] = box.map((v) => v * 1000) as [number, number, number, number];
  return (
    <svg
      viewBox={[x, y, w, h].map((v) => v.toFixed(0)).join(' ')}
      role="img"
      aria-label="The arm from the side"
      className="side"
    >
      <path className="ground" d={`M-900 ${ground + 2}H900`} />
      {legs.map((leg, i) => leg.length > 0 && <path key={i} className="legline" d={path(leg)} />)}
      <rect className="trunk" x={back} y={-14} width={front - back} height={28} rx={6} />
      {foot && <rect className="post" x={foot[0] - 16} y={foot[1]} width={32} height={Math.max(0, -14 - foot[1])} />}
      <text className="way" x={x + w - 12} y={ground - 10} textAnchor="end">
        {Math.abs(heading) < Math.PI / 8 ? 'Front' : upper(direction(heading))}
      </text>
      {ghost && (
        <path
          className="ghost"
          d={path([...ghost.spots.map((s) => mm(s.at)), ...(ghost.tip ? [mm(ghost.tip)] : [])])}
        />
      )}
      <g className="arm">
        {eye && holds && <path className="legline" d={path([holds, eye])} />}
        {wrist && end && <Hand from={wrist} to={end} half={4 + part * 16} />}
        <path className="bone" d={path(bones)} />
        <path className="bone2" d={path(bones)} />
        {eye && (
          <rect
            className="eye"
            x={-12}
            y={-6}
            width={24}
            height={14}
            rx={3}
            transform={`translate(${eye.map((v) => v.toFixed(1)).join(' ')}) rotate(${lean.toFixed(1)})`}
          />
        )}
      </g>
      <Servos spots={servos} r={R_ARM} {...marks} />
    </svg>
  );
}

// ---------------------------------------------------------------- pictures: a drawing with buttons

interface Stop {
  id: string;
  /** Up and Down go from part to part, Left and Right to the next button */
  part: string;
  spoken: string;
  to: string;
  at: Box;
  /** a servo: a round button; a click selects the servo nearest to it */
  servo?: Dot;
  label?: { at: Dot; side: 'left' | 'right'; text: ReactNode };
}
const pc = (v: number, of: number) => `${((v / of) * 100).toFixed(2)}%`;
const servoStop = (app: App, { joint, at: [x, y] }: Spot, r: number, part: string, { bad, looks }: Marks): Stop => {
  const level = looks ? undefined : bad?.get(joint);
  const says = [servoOf(app.info, joint), level && upper(level), looks?.get(joint)?.spoken];
  return {
    id: joint,
    part,
    spoken: says.filter(Boolean).join(', '),
    to: linkOf(app.info, joint),
    at: [x - r, y - r, 2 * r, 2 * r],
    servo: [x, y],
  };
};
function Picture({
  name,
  look,
  box,
  stops,
  selected,
  setLit,
  children,
}: {
  name: string;
  look: string;
  box: Box;
  stops: Stop[];
  selected?: string;
  setLit?: (part: string) => void;
  children: ReactNode;
}) {
  const { go } = useApp();
  const [focus, setFocus] = useState<string>();
  const frame = useRef<HTMLDivElement>(null);
  const found = [focus, selected].map((id) => stops.findIndex((s) => s.id === id)).find((i) => i >= 0);
  const now = found ?? 0;
  const move = (e: KeyboardEvent) => {
    if (!e.key.startsWith('Arrow')) return;
    e.preventDefault();
    const way = /Down|Right/.test(e.key) ? 1 : -1;
    const part = stops[now]?.part;
    let next = now;
    do next = (next + way + stops.length) % stops.length;
    while (/Up|Down/.test(e.key) && next !== now && stops[next]?.part === part);
    if (/Up|Down/.test(e.key)) next = stops.findIndex((s) => s.part === stops[next]?.part);
    frame.current?.querySelectorAll<HTMLElement>('.hit')[next]?.focus();
  };
  /** Small buttons may lie over each other where the picture is small. */
  const nearest = (e: MouseEvent, stop: Stop): Stop => {
    const r = frame.current?.getBoundingClientRect();
    if (!r || !stop.servo || !e.detail) return stop; // a key has no place
    const [x, y] = [
      box[0] + ((e.clientX - r.left) / r.width) * box[2],
      box[1] + ((e.clientY - r.top) / r.height) * box[3],
    ];
    const far = ({ servo }: Stop) => (servo ? Math.hypot(servo[0] - x, servo[1] - y) : Infinity);
    return stops.reduce((best, s) => (far(s) < far(best) ? s : best), stop);
  };
  return (
    <div
      className={look}
      role="group"
      aria-label={`${name}. Arrow keys move from part to part.`}
      ref={frame}
      onKeyDown={move}
    >
      {children}
      {stops.map((stop, i) => {
        const { id, part, spoken, at: [x, y, w, h], servo, label } = stop; // prettier-ignore
        const place = servo
          ? { left: pc(servo[0] - box[0], box[2]), top: pc(servo[1] - box[1], box[3]) }
          : { left: pc(x - box[0], box[2]), top: pc(y - box[1], box[3]), height: pc(h, box[3]) };
        return (
          <button
            type="button"
            key={id}
            className={`hit ${servo ? 'servo' : ''}`}
            tabIndex={i === now ? 0 : -1}
            aria-label={spoken}
            aria-current={servo && id === selected ? 'true' : undefined}
            title={servo && spoken}
            style={{ ...place, width: pc(w, box[2]) }}
            onClick={(e) => go(nearest(e, stop).to)}
            onFocus={() => {
              setFocus(id);
              setLit?.(part);
            }}
            onBlur={() => {
              setFocus(undefined);
              setLit?.('');
            }}
            onPointerEnter={() => setLit?.(part)}
            onPointerLeave={() => setLit?.('')}
          >
            {label && (
              <span
                className={`lab ${label.side === 'right' ? 'ends' : ''}`}
                style={{ left: pc(label.at[0] - x, w), top: pc(label.at[1] - y, h) }}
              >
                {label.text}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}
/** Which servos hold and which have a fault, for a drawing. */
function useMarks() {
  const { info, state, view, faultList } = useApp();
  const bad = new Map<string, Fault['level']>();
  for (const f of [...faultList].reverse()) for (const p of f.parts) bad.set(p, f.level);
  const on = (joint: string) => !lost(view) && state?.holding[info.joints.findIndex((j) => j.name === joint)] === true;
  return { bad, on };
}

/** The robot from above with a button on every part and every servo of a leg. */
export function BodyPicture({
  selected,
  lit,
  setLit,
  looks,
}: {
  selected?: string;
  lit?: string;
  setLit?: (part: string) => void;
  looks?: Map<string, Look>;
}) {
  const app = useApp();
  const { info } = app;
  const { edge, legs, arm, camera, scanner } = useAbove(info);
  const { bad, on } = useMarks();
  const worst = (parts: string[]) => {
    const levels = parts.flatMap((p) => bad.get(p) ?? []);
    return levels.includes('warning') ? 'warning' : levels[0];
  };
  const says = (name: string, level?: Fault['level']) => ({
    spoken: `${name}${level ? `, ${upper(level)}` : ''}`,
    text: <>{name}{level && <Mark level={level} word={false} />}</>,
  }); // prettier-ignore
  const [left, top, width, height] = BOX;
  const legStops = legs.flatMap(({ slot, title, spots, foot }): Stop[] => {
    const joints = spots.map((s) => s.joint);
    const level = looks ? undefined : worst(joints);
    const side = foot[0] < 0 ? 'left' : 'right';
    const inner = Math.min(...spots.map((s) => Math.abs(s.at[0]))) - R;
    const ys = [...spots.map((s) => s.at[1]), foot[1]];
    // the name stands beside the foot, that of a middle leg under it, where there is no room beside it
    const beside = !slot.endsWith('middle');
    const under = beside ? foot[1] - 8 : foot[1] + 17;
    const from = Math.max(top, Math.min(...ys, under) - R - 3);
    const to = Math.min(top + height, Math.max(...ys, under + 20) + R + 3);
    const open = joints.find((j) => bad.has(j)) ?? joints[Math.min(1, joints.length - 1)];
    return [
      {
        id: slot,
        part: slot,
        spoken: says(`${title} leg`, level).spoken,
        to: open ? linkOf(info, open) : '/legs',
        at: [side === 'left' ? left : inner, from, width / 2 - inner, to - from],
        label: beside
          ? {
              at: [foot[0] + (side === 'left' ? -18 : 18), under],
              side: side === 'left' ? 'right' : 'left',
              text: says(title, level).text,
            }
          : { at: [side === 'left' ? left : -left, under], side, text: says(title, level).text },
      },
      ...spots.map((s) => servoStop(app, s, R, slot, { bad, looks })),
    ];
  });
  const [scan, color] = ['scan', 'color'].map((kind) => info.sensors.find((s) => s.kinds.includes(kind)));
  const base = arm[0]?.at;
  // the parts on the deck lie close together: their names stand beside it, each at the end of a line
  const front = Math.min(0, ...legs.map((l) => l.spots[0]?.at[1] ?? 0));
  const names = { lidar: [-edge - 4, front / 2], limb: [edge + 4, front / 2], camera: [48, front - 74] } as const;
  const deck: Stop[] = [];
  const add = (id: keyof typeof names, name: string, joints: string[], to: string, at: Box) => {
    const { spoken, text } = says(name, worst(joints));
    const [x, y] = names[id];
    deck.push({ id, part: id, spoken, to, at, label: { at: [x, y - 9], side: x < 0 ? 'right' : 'left', text } });
  };
  if (!looks && scan && scanner)
    add('lidar', scan.title, [scan.name], '/lidar', [scanner[0] - 22, scanner[1] - 22, 44, 44]);
  if (!looks && color && camera)
    add('camera', color.title, [color.name], '/camera', [camera[0] - 40, camera[1] - 27, 80, 40]);
  if (!looks && base)
    add(
      'limb',
      'Arm',
      arm.map((s) => s.joint),
      '/arm',
      // above the camera, which hangs over the folded arm and stays free at both ends
      [base[0] - 20, base[1] - 26, 40, Math.max(...arm.map((s) => s.at[1])) - base[1] + 36],
    );
  const line = (id: keyof typeof names, [x, y]: Dot) => {
    const [tx, ty] = names[id];
    return deck.some((s) => s.id === id) && <path d={`M${x} ${y}L${tx - Math.sign(tx) * 3} ${ty}`} />;
  };
  return (
    <Picture
      name="The robot from above"
      look="bodybox"
      box={BOX}
      stops={[...legStops, ...deck]}
      selected={selected}
      setLit={setLit}
    >
      <BodyDrawing info={info} bad={bad} on={on} selected={selected} lit={lit} looks={looks} />
      <svg className="body leaders" viewBox={BOX.join(' ')} aria-hidden="true">
        {scanner && line('lidar', [scanner[0] - 15, scanner[1] + 12])}
        {base && line('limb', [base[0] + 25, base[1]])}
        {camera && line('camera', [camera[0] + 34, camera[1] - 9])}
      </svg>
    </Picture>
  );
}

/** The arm from the side with a button on every servo. */
export function LimbPicture({
  angles,
  target,
  selected,
  looks,
}: {
  angles: Record<string, number>;
  target?: string;
  selected?: string;
  looks?: Map<string, Look>;
}) {
  const app = useApp();
  const { info, shape } = app;
  const { bad, on } = useMarks();
  if (!shape) return null;
  const { spots, box } = armSide(info, shape, angles);
  const [x, y, w, h] = box;
  const stops = spots.map((s) => servoStop(app, s, R_ARM / 1000, s.joint, { bad, looks }));
  return (
    <Picture name="The arm from the side" look="sidebox" box={[x, y, w, h]} stops={stops} selected={selected}>
      <LimbDrawing angles={angles} target={target} bad={bad} on={on} selected={selected} looks={looks} />
    </Picture>
  );
}

/** The servos of the arm in a row, from its base to the gripper: here every one has room for its text and its name. */
export function LimbRow({ looks }: { looks: Map<string, Look> }) {
  const app = useApp();
  const arm = app.info.joints.filter((j) => j.direct);
  const step = 416 / Math.max(1, arm.length - 1);
  const spots = arm.map((j, i): Spot => ({ joint: j.name, at: [30 + i * step, 50] }));
  const box: Box = [0, 0, 500, 90];
  const last = spots.at(-1)?.at;
  if (!last) return null;
  return (
    <Picture
      name="The servos of the arm"
      look="rowbox"
      box={box}
      stops={spots.map((s) => servoStop(app, s, R, s.joint, { looks }))}
    >
      <svg className="body" viewBox={box.join(' ')} aria-hidden="true">
        <Hand from={last} to={[last[0] + 48, last[1]]} half={9} />
        <path className="bone" d={path(spots.map((s) => s.at))} />
        <path className="bone2" d={path(spots.map((s) => s.at))} />
        <Servos spots={spots} r={R} looks={looks} />
        {spots.map(({ joint, at: [x] }, i) => (
          <text key={joint} className="nm" x={x} y={82} textAnchor="middle">
            {arm[i]?.title}
          </text>
        ))}
      </svg>
    </Picture>
  );
}
