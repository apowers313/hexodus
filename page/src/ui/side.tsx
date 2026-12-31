// The robot from the side: right is where the arm points, so the arm is never seen shortened. Hand and body can be dragged.
import { type PointerEvent, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { type Body, chain, type Hand, linesOf, mix } from '../robot/hand.ts';
import { measured } from '../robot/moves.ts';
import { direction } from '../robot/sensors.ts';
import { childOf, place, type Shape, type Vec } from '../robot/shape.ts';
import type { RobotInfo } from '../contract/http.ts';
import { bodyUnknown, upper } from '../robot/words.ts';
import { ready, slow, useApp } from './app.ts';
import { pointerOf } from './controls.ts';
import { Picture, servoStop, Servos, useMarks } from './body.tsx';
import { useControls } from './groups.tsx';

type Point = [number, number];
const line = (list: Point[]) => list.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`).join('');

const R = 12; // pixels: half of the least size of a button
/**
 * The places of the arm's servos in the picture. `to`: from the plane of the arm, `along` it and up. A servo that turns
 * the arm about itself stands beside it, because its axis runs through its neighbor.
 */
export function armSpots(info: RobotInfo, shape: Shape, hand: Hand | undefined, angles: Record<string, number>, along: (x: number, y: number) => number, to: (r: number, z: number) => Point) {
  const places = place(shape, angles);
  const spots = info.joints.filter((j) => j.direct).flatMap(({ name }) => {
    const found = places.get(childOf(shape, name))?.at;
    return found ? [{ joint: name, at: to(along(found[0], found[1]), found[2]) }] : [];
  });
  return spots.map(({ joint, at: [x, y] }, i) => {
    const side = joint === hand?.yaw ? 1 : joint === hand?.roll ? -1 : 0;
    const [nx, ny] = spots[i + 1]?.at ?? [x, y - 1];
    const long = Math.hypot(nx - x, ny - y) || 1;
    const away = (side * 1.85 * R) / long;
    return { joint, at: [x - away * (ny - y), y + away * (nx - x)] as Point };
  });
} // prettier-ignore

/**
 * `point`: a stored position to be drawn dashed although nobody goes there yet. `selected`: with it every servo of the arm
 * is a button with its number.
 */
export function SidePicture({ point, selected }: { point: string; selected?: string }) {
  const app = useApp();
  const { info, shape, state, view } = app;
  const [controls, shown] = useControls();
  const { bad, on } = useMarks();
  const svg = useRef<SVGSVGElement>(null);
  const [[w, h], setSize] = useState<Point>([0, 0]);
  const from = useRef<{ by: string; what: 'hand' | 'body'; r: number; z: number } | null>(null);
  useEffect(() => controls.onLetGo((by) => {
    if (by === undefined || by === from.current?.by) from.current = null;
  }), [controls]);
  const [aim, setAim] = useState<Point>([0, 0]);
  const dead = bodyUnknown(view) || !shape;
  useLayoutEffect(() => {
    const el = svg.current;
    if (!el) return;
    const watch = new ResizeObserver(() => { setSize([el.clientWidth, el.clientHeight]); });
    watch.observe(el);
    return () => { watch.disconnect(); };
  }, [dead]); // prettier-ignore
  if (dead) return <p className="noscan">No data</p>;

  const { hand } = controls;
  const angles = measured(info, state);
  const legs = linesOf(shape, info, angles);
  const low = -Math.min(0, ...legs.flat().map((p) => p[2]));
  const body: Body = controls.standsNow() ?? { height: low, roll: 0, pitch: 0 };
  const yaw = (hand && angles[hand.yaw]) ?? 0;
  const [cos, sin] = [Math.cos(yaw), Math.sin(yaw)];
  const [ox, oy, long] = hand ? [hand.x, hand.y, hand.parts[0] + hand.parts[1] + hand.parts[2]] : [0, 0, 0.15];
  /** how far a point of the body lies along the arm */
  const along = (x: number, y: number) => (x - ox) * cos + (y - oy) * sin;

  // the picture holds the arm stretched out to all sides over the highest body
  const high = (info.pose_limits.height?.[1] ?? 0.1) + (hand?.z ?? 0.1) + long;
  const k = Math.min(w / (2.2 * long), h / high);
  const [x0, y0] = [w / 2 - 0.05 * k, h - 0.022 * k];
  const px = (x: number, y: number): Point => [x0 + x * k, y0 - y * k];
  /** From the arm's plane to the picture: the body leans as a whole, the floor stays. */
  const lean = (b: Body) => {
    const slope = -cos * b.pitch + sin * b.roll;
    const [c, n] = [Math.cos(slope), Math.sin(slope)];
    const ax = ox * cos + oy * sin;
    return {
      to: (r: number, z: number): Point => px((r + ax) * c - z * n - ax, b.height + (r + ax) * n + z * c),
      back: (x: number, y: number): Point => [(x + ax) * c + (y - b.height) * n - ax, -(x + ax) * n + (y - b.height) * c],
    };
  };
  const now = lean(body);
  /** what the lean to the side of the picture adds to the height of a point: with it all feet stand on the floor */
  const across = ([x, y]: Vec) => (-(x - ox) * sin + (y - oy) * cos) * (sin * body.pitch + cos * body.roll);
  const box = (at: typeof now, [x1, x2]: Point, [z1, z2]: Point) => `${line([at.to(x1, z1), at.to(x2, z1), at.to(x2, z2), at.to(x1, z2)])}Z`;
  const wide = (points: Point[]): Point => {
    const list = points.map(([x, y]) => along(x, y));
    return [Math.min(...list), Math.max(...list)];
  };
  const hull = wide(info.outline);
  const solids = (hand?.boxes ?? []).map(({ name, low: a, high: b }) => ({
    name, across: wide([[a[0], a[1]], [a[0], b[1]], [b[0], a[1]], [b[0], b[1]]]), up: [a[2] + 0.01, b[2] - 0.01] as Point,
  }));
  const deck: Point = solids[0]?.up ?? [-0.02, 0.03];
  const ofBody = ({ name }: { name: string }) => name === solids[0]?.name;
  // drawn twice, first with lines and then without: so only the line round all of them is seen
  const side = [box(now, hull, deck), ...solids.filter(ofBody).map((s) => box(now, s.across, s.up))].join('');

  const bones = (q: Record<string, number>) => {
    if (!hand) return undefined;
    const c = chain(hand, q);
    const points = [{ r: 0, z: deck[1] }, c.shoulder, c.elbow, c.wrist, c.knuckle];
    return { c, d: line(points.map((p) => now.to(p.r, p.z))), tip: now.to(c.tip.r, c.tip.z) };
  };
  const arm = bones(angles);
  const pose = info.poses[shown.pose || point];
  const ghost = pose && bones({ ...angles, ...pose });
  const led = controls.body;
  const target = led && (shown.dragging === 'body' || shown.on.includes('body-level')) ? { ...led, ...(shown.dragging ? { height: aim[1] } : { roll: 0, pitch: 0 }) } : undefined;

  const grip = info.joints.find((j) => j.direct && j.opening);
  const [closed, open] = grip?.opening ?? [0, 1];
  const jaw = mix(0.004, 0.024, (((grip && angles[grip.name]) ?? closed) - closed) / (open - closed));
  /** a point beside the hand: so far along it, so far over it */
  const beside = (far: number, up: number): Point => {
    if (!arm) return [0, 0];
    const { wrist, f } = arm.c;
    return now.to(wrist.r + far * Math.sin(f) - up * Math.cos(f), wrist.z + far * Math.cos(f) + up * Math.sin(f));
  };
  const long3 = hand?.parts[2] ?? 0;

  const can = ready(app, 'joints') && !slow(view);
  const canBody = ready(app, 'pose') && !slow(view) && info.pose_limits.height !== undefined;
  const meters = (e: PointerEvent): Point => {
    const r = svg.current?.getBoundingClientRect();
    return r ? [(e.clientX - r.left - x0) / k, (y0 - (e.clientY - r.top)) / k] : [0, 0];
  };
  const follow = (e: PointerEvent, first = '') => {
    const start = from.current;
    if (start?.by !== pointerOf(e)) return;
    const [x, y] = meters(e);
    let on: boolean;
    if (start.what === 'hand') {
      const [r, z] = now.back(x, y);
      on = controls.dragTo({ what: 'hand', r: r + start.r, z: z + start.z }, first);
      setAim([r + start.r, z + start.z]);
    } else {
      const [least = 0, most = 0] = info.pose_limits.height ?? [];
      const height = Math.max(least, Math.min(most, y + start.z));
      on = controls.dragTo({ what: 'body', to: { height } }, first);
      setAim([0, height]);
    }
    if (!on) from.current = null;
  };
  const grab = (e: PointerEvent<SVGSVGElement>) => {
    const what = e.target instanceof Element ? e.target.getAttribute('data-grab') : null;
    if (e.button || from.current || (what !== 'hand' && what !== 'body')) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    const by = pointerOf(e);
    const [x, y] = meters(e);
    if (what === 'hand' && hand) {
      const { tip } = chain(hand, controls.armNow() ?? angles);
      const [r, z] = now.back(x, y);
      from.current = { by, what, r: tip.r - r, z: tip.z - z };
    } else from.current = { by, what, r: 0, z: body.height - y };
    follow(e, by);
  };
  const goal = shown.dragging === 'hand' ? now.to(...aim) : undefined;
  const [bx, by] = now.to(hull[0] * 0.6 + hull[1] * 0.4, (deck[0] + deck[1]) / 2);
  const spots = selected === undefined || !w ? [] : armSpots(info, shape, hand, angles, along, now.to);
  const inside = (
    <>
      <svg ref={svg} role="img" aria-label="The robot from the side of its arm" onPointerDown={grab} onPointerMove={(e) => { follow(e); }}>
        {w > 0 && (
          <>
            <path className="ground" d={`M0 ${y0 + 2}H${w}`} />
            {shown.dragging === 'hand' && hand && <circle className="reach" cx={now.to(0, hand.z)[0]} cy={now.to(0, hand.z)[1]} r={long * k} />}
            {legs.map((leg, i) => (
              <path key={info.legs[i]?.name} className={`legline ${behind(leg[0], yaw) ? 'far' : ''}`} d={line(leg.map((p) => now.to(along(p[0], p[1]), p[2] + across(p))))} />
            ))}
            <path className={`deckside ${shown.dragging === 'body' ? 'lit' : ''}`} d={side} />
            <path className="deckside" style={{ stroke: 'none' }} d={side} />
            {solids.filter((s) => !ofBody(s)).map((s, i) => <path key={i} className="lidarside" d={box(now, s.across, s.up)} />)}
            <text className="rt" x={cos > -0.35 ? w - 8 : 8} y={y0 - 8} textAnchor={cos > -0.35 ? 'end' : 'start'}>{Math.abs(cos) > 0.35 ? 'Front' : upper(direction(yaw))}</text>
            {target && <path className="dashed" d={box(lean(target), hull, deck)} />}
            {arm && (
              <g className="arm">
                <path className="bone" style={{ strokeWidth: 0.034 * k }} d={arm.d} />
                <path className="bone2" style={{ strokeWidth: 0.026 * k }} d={arm.d} />
                {[arm.c.shoulder, arm.c.elbow, arm.c.wrist].map((p, i) => {
                  const title = info.joints.find((j) => j.name === hand?.tilts[i])?.title ?? '';
                  const [x, y] = now.to(p.r, p.z);
                  return <circle key={title} className={shown.limit.startsWith(title) ? 'end' : ''} cx={x} cy={y} r={0.0135 * k} />;
                })}
                <path className="jaws" style={{ strokeWidth: 0.009 * k }} d={[1, -1].map((s) => line([beside(long3 * 0.62, 0), beside(long3 * 0.75, s * (jaw + 0.006)), beside(long3, s * jaw)])).join('')} />
                {hand?.eye && <path className="eyeside" d={`${line([[-0.014, -0.012], [-0.014, 0.013], [0.013, 0.013], [0.013, -0.012]].map(([a = 0, u = 0]) => beside((hand.eye?.[0] ?? 0) + a, (hand.eye?.[1] ?? 0) + u)))}Z`} />}
              </g>
            )}
            {ghost && <><path className="dashed" d={ghost.d} /><circle className="dashed" cx={ghost.tip[0]} cy={ghost.tip[1]} r="9" /></>}
            {canBody && (
              <>
                <path className="bodygrip" d={`M${bx - 5} ${by - 8}l5 -6 5 6M${bx - 5} ${by + 8}l5 6 5 -6`} />
                <path className="grab" data-grab="body" d={box(now, hull, [deck[0] - 0.005, deck[1] + 0.005])} />
              </>
            )}
            {can && arm && (
              <>
                <circle className={`handle ${goal ? 'lit' : ''}`} cx={arm.tip[0]} cy={arm.tip[1]} r="13" />
                <path className="grab line" data-grab="hand" d={line([now.to(arm.c.knuckle.r, arm.c.knuckle.z), arm.tip])} />
              </>
            )}
            {goal && arm && <><path className={`dashed ${shown.limit ? 'barred' : ''}`} d={line([arm.tip, goal])} /><circle className={`dashed ${shown.limit ? 'barred' : ''}`} cx={goal[0]} cy={goal[1]} r="10" /></>}
            <Servos spots={spots} r={R} bad={bad} on={on} selected={selected} />
          </>
        )}
      </svg>
      {shown.limit ? <p className="limit">{shown.limit}</p> : !shown.dragged && can && <p className="draghint">Drag the hand or the body</p>}
    </>
  );
  if (selected === undefined) return <div className="side">{inside}</div>;
  const stops = spots.map((s) => servoStop(app, s, R, s.joint, { bad }));
  return <Picture name="The arm from the side" look="side" box={[0, 0, w || 1, h || 1]} stops={stops} selected={selected}>{inside}</Picture>;
} // prettier-ignore
const behind = (hip: Vec | undefined, yaw: number) => !!hip && -hip[0] * Math.sin(yaw) + hip[1] * Math.cos(yaw) > 0;
