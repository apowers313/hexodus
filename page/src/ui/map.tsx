// The lidar map: what the lidar sees around the robot, from above, front up. The nearest thing is marked on it, and a drag
// on it walks. It fills its panel.
import { type CSSProperties, type PointerEvent, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import type { RobotInfo } from '../contract/http.ts';
import { chain, linesOf } from '../robot/hand.ts';
import { measured } from '../robot/moves.ts';
import { direction, type Item, readScan, type Reading } from '../robot/sensors.ts';
import { place, type Shape } from '../robot/shape.ts';
import { type Place, placesOf, type Way } from '../robot/way.ts';
import { blind } from '../robot/words.ts';
import { useApp } from './app.ts';
import { type Curve, pointerOf } from './controls.ts';
import { front, healthOf, nearestTo, scannerOf, seconds, Why } from './pictures.tsx';
import './map.css';

const METER = 100; // units of the drawing
const SIDE = 300; // from the robot to the edge
const RINGS = [1, 2]; // meters
type Box = readonly [left: number, top: number, right: number, bottom: number];
type Spot = readonly [x: number, y: number];

const outlinePath = (info: RobotInfo) =>
  `M${info.outline.map(([x, y]) => `${(-y * METER).toFixed(1)} ${(-x * METER).toFixed(1)}`).join('L')}Z`;
/** Where on the robot the lidar stands, meters ahead and left. */
const seatOf = (shape: Shape | undefined, item: Item) => (shape && place(shape, {}).get(item.head.frame)?.at) ?? [0, 0];

const hits = (a: Box, list: readonly Box[]) =>
  list.filter((b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]).length;
/** So much better another place for the plate must be: more than any two free places beside the ring differ. */
const CLEARLY_BETTER = 3;
const ROBOT: Box = [-24, -31, 24, 22];
let beside: Spot | undefined;
/**
 * Where the mark of the nearest thing stands: its ring, or an arrow at the edge where the thing is beyond what is in view, and
 * the plate with its distance. The plate takes the free place nearest to the ring, rather on the side away from the robot:
 * never under what lies over the map, then not on the ring, not on the robot, not on a label.
 * It stays beside the ring where it was (`was`, from the ring: there is one map on a screen) until another place is clearly better.
 * `half`: of what is in view. `fs`: the height of the text. `long`: how long the distance is. `px`: one pixel.
 */
export function nearMark([x, y]: Spot, half: Spot, fs: number, long: number, px: number, over: readonly Box[], labels: readonly Box[], was = beside) {
  const r = Math.max(9, fs * 0.45);
  const edge = 3 * px;
  const k = Math.min(1, (half[0] - r - edge) / Math.abs(x || 1e-9), (half[1] - r - edge) / Math.abs(y || 1e-9));
  const [mx, my] = [x * k, y * k];
  const far = Math.hypot(mx, my) || 1;
  const [ux, uy] = [mx / far, my / far];
  const [w, h] = [long + fs * 0.5, fs * 1.35];
  const most = [Math.max(0, half[0] - edge - w / 2), Math.max(0, half[1] - edge - h / 2)] as const;
  type Plate = { at: Spot; box: Box; cost: number };
  const plateAt = (cx: number, cy: number): Plate => {
    const b: Box = [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2];
    const away = Math.hypot(Math.max(b[0] - mx, 0, mx - b[2]), Math.max(b[1] - my, 0, my - b[3]));
    const outward = (ux * (cx - mx) + uy * (cy - my)) / (Math.hypot(cx - mx, cy - my) || 1);
    const onRing = Math.max(0, 1 - away / (r + fs * 0.2)); // 0: not at all, 1: onto its middle
    const cost =
      hits(b, over) * 1000 + (onRing && 300 * (1 + onRing)) + hits(b, [ROBOT]) * 100 + hits(b, labels) * 10 + away / fs - outward;
    return { at: [cx, cy], box: b, cost };
  };
  let best: Plate | undefined;
  for (let cy = -most[1]; cy <= most[1]; cy += fs / 2)
    for (let cx = -most[0]; cx <= most[0]; cx += fs / 2) {
      const plate = plateAt(cx, cy);
      if (!best || plate.cost < best.cost) best = plate;
    }
  if (was && best) {
    const within = (n: number, most: number) => Math.max(-most, Math.min(most, n));
    const old = plateAt(within(mx + was[0], most[0]), within(my + was[1], most[1]));
    if (old.cost < best.cost + CLEARLY_BETTER) best = old;
  }
  beside = best && [best.at[0] - mx, best.at[1] - my];
  return { ring: [mx, my] as Spot, r, from: [mx - ux * r, my - uy * r] as Spot, beyond: k < 1, turn: (Math.atan2(uy, ux) * 180) / Math.PI, plate: best };
} // prettier-ignore

let pen: CanvasRenderingContext2D | null | undefined;
/** How long a bold text is, in pixels. */
function longOf(text: string, family: string, size: number): number {
  pen ??= document.createElement('canvas').getContext('2d');
  if (!pen) return text.length * size * 0.6;
  pen.font = `700 ${size}px ${family}`;
  return pen.measureText(text).width;
}

/** The nearest thing, for the eye and for who does not see the map. */
export function useNear(reading: Reading, every = 0) {
  const app = useApp();
  const health = healthOf(reading, blind(app.view), every);
  const near = reading.item && health !== 'none' ? nearestTo(app, reading.item) : undefined;
  if (!near) return undefined;
  const text = `${near.far.toFixed(2)} m`;
  const way = direction(near.angle);
  return { angle: near.angle, far: near.far, text, way, said: `Nearest object ${text}, ${way}` };
}

export interface Steer {
  start: (curve: Curve, by: string) => boolean;
  turn: (curve: Curve) => boolean;
  on: boolean;
  /** why it does not walk now */
  why: string;
}
const START = 12; // pixels from where the finger landed: a touch alone never walks
const WIDE = 200; // pixels: on a smaller map nobody can steer

interface MapProps {
  reading: Reading;
  /** milliseconds between two scans, where they are asked for less often */
  every?: number;
  /** the connection is lost: what was seen last stays */
  old?: boolean;
  /** where it walks, or would walk */
  way?: Way;
  /** walking by a drag */
  steer?: Steer;
}
export function LidarMap({ reading, every = 0, old = false, way, steer }: MapProps) {
  const { info, view, controls, live, shape } = useApp();
  const box = useRef<HTMLDivElement>(null);
  const from = useRef<{ by: string; x: number; y: number; going: boolean } | null>(null);
  const hatch = useId();
  const [seen, setSeen] = useState<{ w: number; h: number; text: number; family: string; over: Box[] }>({ w: 0, h: 0, text: 12, family: '', over: [] });
  useEffect(
    () =>
      controls.onLetGo((by) => {
        if (by === undefined || by === from.current?.by) from.current = null;
      }),
    [controls],
  );
  const look = () => {
    const el = box.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const near = [...(el.parentElement?.parentElement ?? el).querySelectorAll('.grip')];
    const over = near.filter((e) => e.getClientRects().length).map((e): Box => {
      const b = e.getBoundingClientRect();
      return [b.left - r.left - r.width / 2, b.top - r.top - r.height / 2, b.right - r.left - r.width / 2, b.bottom - r.top - r.height / 2];
    }); // prettier-ignore
    const { fontSize, fontFamily } = getComputedStyle(el);
    const now = { w: r.width, h: r.height, text: parseFloat(fontSize), family: fontFamily, over };
    setSeen((was) => (JSON.stringify(was) === JSON.stringify(now) ? was : now));
  };
  useLayoutEffect(look);
  useEffect(() => {
    const watch = new ResizeObserver(look);
    if (box.current) watch.observe(box.current);
    return () => watch.disconnect();
  }, []);

  const health = healthOf(reading, blind(view), every);
  const nothing = !reading.item || (health === 'none' && !old);
  const scanner = scannerOf(info);
  const near = useNear(reading, every);
  const side = Math.max(seen.w, seen.h);
  const px = side ? (2 * SIDE) / side : 1; // one pixel in units of the drawing
  const fs = seen.text * px;
  const half: Spot = side ? [(seen.w * px) / 2, (seen.h * px) / 2] : [SIDE, SIDE];
  const [ahead = 0, left = 0] = reading.item ? seatOf(shape, reading.item) : [];
  const at = (angle: number, far: number): Spot => [-(Math.sin(angle) * far + left) * METER, -(Math.cos(angle) * far + ahead) * METER]; // prettier-ignore

  // a label that the edge of a small map would cut, or that lies under something, is left out
  const over = seen.over.map(([a, b, c, d]): Box => [a * px, b * px, c * px, d * px]);
  const inView = ({ b }: { b: Box }) => b[0] >= -half[0] && b[1] >= -half[1] && b[2] <= half[0] && b[3] <= half[1];
  const labels = [
    ...RINGS.map((m) => {
      const [x, y] = [m * METER * 0.707 + fs * 0.3, -m * METER * 0.707 - fs * 0.3];
      return { text: `${m} m`, x, y, mid: false, b: [x, y - fs * 0.9, x + fs * 2, y + fs * 0.3] as Box };
    }),
    ...(scanner?.blind ?? []).map(([a, b]) => {
      const [x, y] = [-Math.sin((a + b) / 2) * METER, -Math.cos((a + b) / 2) * (METER + fs)];
      return { text: 'Blind spot', x, y, mid: true, b: [x - fs * 2.8, y - fs * 0.9, x + fs * 2.8, y + fs * 0.3] as Box };
    }),
  ].filter((label) => inView(label) && !hits(label.b, over));
  const mark =
    near && side
      ? nearMark(at(near.angle, near.far), half, fs, longOf(near.text, seen.family, seen.text) * px, px,
          over, labels.map(({ b }) => b))
      : undefined; // prettier-ignore

  const curve = (e: PointerEvent): Curve => {
    const f = from.current;
    if (!f) return [0, 0, 0];
    const full = Math.max(2 * START, seen.h / 3);
    const part = (d: number) =>
      Math.abs(d) < START ? 0 : Math.max(-1, Math.min(1, (d - Math.sign(d) * START) / (full - START)));
    return [part(f.y - e.clientY), 0, -1.3 * part(e.clientX - f.x)];
  };
  const corner = (a: number) => `${(-Math.sin(a) * 1400).toFixed(1)} ${(-Math.cos(a) * 1400).toFixed(1)}`;
  const v = (n: number) => n.toFixed(1);
  return (
    <div
      ref={box}
      className={`lidarmap ${steer ? 'steer' : ''} ${steer?.on ? 'pressed' : ''}`}
      onPointerDown={(e) => {
        if (!steer || e.button || from.current || nothing) return;
        if (steer.why) live.note(steer.why);
        else if (seen.w < WIDE) live.note('Enlarge the map to walk by dragging');
        else from.current = { by: pointerOf(e), x: e.clientX, y: e.clientY, going: false };
      }}
      onPointerMove={(e) => {
        const f = from.current;
        if (!steer || f?.by !== pointerOf(e) || !(e.buttons & 1)) return;
        if (f.going) {
          if (!steer.turn(curve(e))) from.current = null;
        } else if (Math.hypot(e.clientX - f.x, e.clientY - f.y) >= START) {
          if (!steer.start(curve(e), f.by)) {
            from.current = null;
            return;
          }
          f.going = true;
          e.currentTarget.setPointerCapture(e.pointerId);
        }
      }}
      onPointerLeave={(e) => {
        if (pointerOf(e) === from.current?.by) from.current = null;
      }}
    >
      {nothing ? (
        <div className="noscan">
          <p>{health === 'starting' ? 'Starting lidar...' : 'No data'}</p>
          {health === 'none' && !blind(view) && <Why reading={reading} of={scanner?.title} />}
        </div>
      ) : (
        <svg
          viewBox={`${-SIDE} ${-SIDE} ${2 * SIDE} ${2 * SIDE}`}
          preserveAspectRatio="xMidYMid slice"
          role="img"
          aria-label={`Lidar map. ${near ? near.said : 'No objects in range'}`}
          style={{ '--px': px, fontSize: fs } as CSSProperties}
        >
          <defs>
            <pattern id={hatch} width="16" height="16" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <path d="M0 0V16" className="l-hatch" />
            </pattern>
          </defs>
          {(scanner?.blind ?? []).map(([a, b]) => (
            <path key={a} fill={`url(#${hatch})`} data-path="blind"
              d={`M0 0L${[0, 0.25, 0.5, 0.75, 1].map((k) => corner(a + (b - a) * k)).join('L')}Z`} />
          ))}
          {RINGS.map((m) => <circle key={m} className="l-ring" r={m * METER} />)}
          {labels.map(({ text, x, y, mid }) => (
            <text key={text} className="l-txt" x={v(x)} y={v(y)} textAnchor={mid ? 'middle' : 'start'}>{text}</text>
          ))}
          <ScanPoints item={reading.item} at={at} />
          <g data-path="around">{way && <AroundWay way={way} />}</g>
          {mark && <path className="l-near" d={`M0 0L${v(mark.from[0])} ${v(mark.from[1])}`} />}
          <RobotAbove />
          {mark && (
            <g data-path="nearest">
              {mark.beyond ? (
                <path className="l-near tip" d={`M${v(mark.r)} 0L${v(-mark.r * 0.6)} ${v(-mark.r * 0.8)}V${v(mark.r * 0.8)}z`}
                  transform={`translate(${v(mark.ring[0])} ${v(mark.ring[1])}) rotate(${v(mark.turn)})`} />
              ) : (
                <circle className="l-near" cx={v(mark.ring[0])} cy={v(mark.ring[1])} r={v(mark.r)} />
              )}
              {mark.plate && (
                <>
                  <rect className="l-plate" x={v(mark.plate.box[0])} y={v(mark.plate.box[1])} rx={v(fs * 0.2)}
                    width={v(mark.plate.box[2] - mark.plate.box[0])} height={v(mark.plate.box[3] - mark.plate.box[1])} />
                  <text className="l-txt l-dist" x={v(mark.plate.at[0])} y={v(mark.plate.at[1])} dy=".35em" textAnchor="middle">{near?.text}</text>
                </>
              )}
            </g>
          )}
        </svg>
      )}
      {health === 'paused' && (
        <div className="notlive">
          <p>{scanner?.title ?? 'Lidar'} paused. Last scan {seconds(reading)} s ago.</p>
        </div>
      )}
    </div>
  );
} // prettier-ignore

/** The robot with its legs and its arm as they are. */
function RobotAbove() {
  const { info, shape, state } = useApp();
  const at = ([x, y]: readonly [number, number, number]) => `${(-y * METER).toFixed(1)} ${(-x * METER).toFixed(1)}`;
  return (
    <g className="l-robot">
      {shape && linesOf(shape, info, measured(info, state)).map((leg, i) => {
        const [hip, foot] = [leg[0], leg.at(-1)];
        return hip && foot && <path key={i} d={`M${at(hip)}L${at(foot)}`} />;
      })}
      <path data-path="outline" d={outlinePath(info)} />
      <ArmFromAbove />
    </g>
  ); // prettier-ignore
}
/** Where the robot's own stop button is, on the robot from above, when its place is known. */
export function Where({ info }: { info: RobotInfo }) {
  const here = info.places?.stop_button;
  if (!here) return null;
  return (
    <figure className="where">
      <svg viewBox="-26 -26 52 52" aria-hidden="true">
        <RobotAbove />
        <circle className="here" cx={-here[1] * METER} cy={-here[0] * METER} r={2} />
      </svg>
      <figcaption>Front is up</figcaption>
    </figure>
  );
}
/** The way of the robot's middle, and how the robot stands at its end. */
function AroundWay({ way }: { way: Way }) {
  const { info } = useApp();
  const at = ([x, y]: Place) => `${(-y * METER).toFixed(1)} ${(-x * METER).toFixed(1)}`;
  const places = placesOf(way);
  const [x, y, a] = places.at(-1) ?? [0, 0, 0];
  return (
    <>
      <path className="l-way" d={`M${places.map(at).join('L')}`} />
      <g transform={`translate(${at([x, y, a])}) rotate(${(-a * 180) / Math.PI})`}>
        <path className="l-end" d={outlinePath(info)} />
        <path className="l-head" d={`M0 ${-front(info) * METER} l-5 8 h10z`} />
      </g>
    </>
  );
}
/** Which way the arm points, and how far. */
function ArmFromAbove() {
  const { controls, info, state } = useApp();
  const { hand } = controls;
  if (!hand) return null;
  const angles = measured(info, state);
  const { r } = chain(hand, angles).tip;
  const turn = angles[hand.yaw] ?? 0;
  const at = (far: number) => `${-METER * (hand.y + far * Math.sin(turn))} ${-METER * (hand.x + far * Math.cos(turn))}`;
  return <path className="l-arm" d={`M${at(0)}L${at(r)}`} />;
}
function ScanPoints({ item, at }: { item: Item | undefined; at: (angle: number, far: number) => Spot }) {
  const list = item ? readScan(item).points : [];
  // ponytail: one path for all points, a circle for each would be drawn anew ten times a second
  const every = Math.max(1, Math.floor(list.length / 360));
  const d = list
    .filter((_, i) => i % every === 0)
    .map(([a, r]) => `M${at(a, r).map((v) => v.toFixed(1)).join(' ')}h.01`)
    .join(''); // prettier-ignore
  return <path d={d} className="l-dots" />;
}
