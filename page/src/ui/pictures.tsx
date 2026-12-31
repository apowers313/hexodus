// The live pictures: camera, depth, and what the lidar sees around the robot. An old picture never passes for a live one.
import {
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import type { RobotInfo } from '../contract/http.ts';
import type { Path } from '../robot/live.ts';
import { chain } from '../robot/hand.ts';
import { measured } from '../robot/moves.ts';
import { fromAbove } from '../robot/drawing.ts';
import { depthAt, type Item, nearest, readScan, type Reading } from '../robot/sensors.ts';
import { inward, place, type Shape, type Vec } from '../robot/shape.ts';
import { blind, whyNothing } from '../robot/words.ts';
import { type App, pictureEvery, useApp, useFeed } from './app.ts';
import { outlinePath } from './body.tsx';
import { Sign } from './signs.tsx';

/** live: fresh; paused: its last item is shown with its age; none: there is nothing to show. */
export type Health = 'live' | 'paused' | 'none' | 'starting';
/** `every`: milliseconds between two items, where they are asked for less than ten times a second. */
export function healthOf(reading: Reading, blinded: boolean, every = 0): Health {
  if (blinded) return 'none';
  if (reading.age === undefined) return reading.error && reading.error !== 'no_data' ? 'none' : 'starting';
  return reading.age > 10 ? 'none' : reading.age > 1 + every / 1000 ? 'paused' : 'live';
}
function Why({ reading }: { reading: Reading }) {
  const why = whyNothing(reading.error);
  return why ? <p>{why}</p> : null;
}
const seconds = (reading: Reading) => Math.round(reading.age ?? 0);

export const cameraOf = (info: RobotInfo) => info.sensors.find((s) => s.kinds.includes('color'));
/** Where on the robot the lidar stands, meters ahead and left. */
const seatOf = (shape: Shape | undefined, item: Item) => (shape && place(shape, {}).get(item.head.frame)?.at) ?? [0, 0];
export const nearestTo = ({ info, shape, state }: Pick<App, 'info' | 'shape' | 'state'>, item: Item) =>
  nearest(readScan(item), info.outline, item.head.frame, shape, measured(info, state));
export const scannerOf = (info: RobotInfo) => info.sensors.find((s) => s.kinds.includes('scan'));

// ---------------------------------------------------------------- where a walk leads

function points([vx, vy, w]: Path): [number, number, number][] {
  let [x, y, a] = [0, 0, 0];
  const out: [number, number, number][] = [[0, 0, 0]];
  for (let i = 0; i < 24; i++) {
    x += (-Math.sin(a) * vx - Math.cos(a) * vy) / 22;
    y += (Math.cos(a) * vx - Math.sin(a) * vy) / 22;
    a += w / 22;
    out.push([x, y, a]);
  }
  return out;
}
/** The path on the floor as the camera sees it, from the lens, the pose of the arm and the height of the body. */
function FloorPath({
  path,
  shape,
  angles,
  item,
  frame,
}: {
  path: Path;
  shape: Shape;
  angles: Record<string, number>;
  item: Item;
  frame: string;
}) {
  const lens = item.parts.get('color')?.part.lens;
  const places = place(shape, angles);
  const eye = places.get(frame);
  if (!lens || !eye || path[0] <= 0) return null;
  const floor = Math.min(...[...places.values()].map((p) => p.at[2]));
  const pixel = (right: number, ahead: number): string[] => {
    const v: Vec = inward(eye, [ahead, -right, floor]);
    return v[2] < 0.12
      ? []
      : [`${((lens.fx * v[0]) / v[2] + lens.cx).toFixed(1)} ${((lens.fy * v[1]) / v[2] + lens.cy).toFixed(1)}`];
  };
  const side = (s: number) =>
    points(path).flatMap(([x, y, a]) => pixel(x + s * Math.cos(a) * 0.13, y + 0.12 + s * Math.sin(a) * 0.13));
  const left = side(-1);
  const right = side(1);
  if (left.length < 2 || right.length < 2) return null;
  return (
    <g data-path="floor">
      <path className="pfill" d={`M${left.join('L')}L${[...right].reverse().join('L')}Z`} />
      <path className="pline" d={`M${left.join('L')}M${right.join('L')}`} />
    </g>
  );
}

// ---------------------------------------------------------------- color

function usePicture(item: Item | undefined): string | undefined {
  const [url, setUrl] = useState<string>();
  const jpeg = item?.parts.get('color')?.bytes;
  useEffect(() => {
    if (!jpeg) return;
    let made = '';
    let shown = false;
    // Not at once: what goes on when a page is left may draw once more, and a picture begun then is one that Safari
    // sends for as a farewell of the page, which the rules of the robot forbid. No timer runs on a page that is left.
    const soon = setTimeout(() => {
      made = URL.createObjectURL(new Blob([jpeg], { type: 'image/jpeg' }));
      // shown only once it is decoded, so that the picture never blinks
      const ahead = new Image();
      ahead.onload = () => {
        if (!made) return;
        shown = true;
        const now = made;
        setUrl((old) => (old && setTimeout(() => URL.revokeObjectURL(old), 1000), now));
      };
      ahead.src = made;
    }, 0);
    return () => {
      clearTimeout(soon);
      if (!shown) URL.revokeObjectURL(made);
      made = '';
    };
  }, [jpeg]);
  return jpeg && url;
}

export function CameraPicture({ reading, path, children }: { reading: Reading; path?: Path; children?: ReactNode }) {
  const { info, shape, state, view } = useApp();
  const camera = cameraOf(info);
  const health = healthOf(reading, blind(view));
  const url = usePicture(reading.item);
  const part = reading.item?.parts.get('color')?.part;
  const [w, h] = [part?.width ?? 640, part?.height ?? 400];
  const shown = (health === 'live' || health === 'paused') && url;
  return (
    <div className={`cam ${shown ? '' : 'gone'}`}>
      {shown && (
        <>
          <img src={url} alt="Live video from the robot" />
          <svg className="over" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="xMidYMid slice" aria-hidden="true">
            {path && health === 'live' && shape && reading.item && camera && (
              <FloorPath
                path={path}
                shape={shape}
                angles={measured(info, state)}
                item={reading.item}
                frame={camera.frame}
              />
            )}
            <path className="aim" d={`M${w / 2} ${h / 2 - w / 46}v${w / 23}M${w / 2 - w / 46} ${h / 2}h${w / 23}`} />
          </svg>
        </>
      )}
      {health === 'live' && shown ? (
        children
      ) : (
        <div className="notlive">
          <p>
            {health === 'starting' || health === 'live'
              ? 'Starting video...'
              : health === 'paused'
                ? `Video paused. Last image ${seconds(reading)} s ago.`
                : 'No video'}
          </p>
          {(health === 'paused' || health === 'none') && !blind(view) && (
            <>
              <Why reading={reading} />
              <p>
                <Sign name="spin" /> Trying again by itself...
              </p>
            </>
          )}
        </div>
      )}
    </div>
  );
}
export function CameraTile() {
  const { info, view } = useApp();
  return <CameraPicture reading={useFeed(cameraOf(info)?.name, { color: 'jpeg' }, pictureEvery(view))} />;
}

// ---------------------------------------------------------------- depth: near is dark, far is light

const NEAR = 0.3;
const FAR = 5;
export function DepthPicture({
  reading,
  every,
  at,
  setAt,
}: {
  reading: Reading;
  every: number;
  at: [number, number];
  setAt: (at: [number, number]) => void;
}) {
  const { view } = useApp();
  const canvas = useRef<HTMLCanvasElement>(null);
  const health = healthOf(reading, blind(view), every);
  const item = reading.item;
  const part = item?.parts.get('depth')?.part;
  useLayoutEffect(() => {
    const found = item?.parts.get('depth');
    const to = canvas.current?.getContext('2d');
    if (!found || !to) return;
    const { width = 0, height = 0 } = found.part;
    const step = Math.max(1, Math.round(width / 320));
    const [w, h] = [Math.floor(width / step), Math.floor(height / step)];
    if (!w || !h) return;
    to.canvas.width = w;
    to.canvas.height = h;
    const image = to.createImageData(w, h);
    const from = new Uint16Array(found.bytes);
    for (let y = 0; y < h; y++)
      for (let x = 0; x < w; x++) {
        const mm = from[y * step * width + x * step] ?? 0;
        const o = (y * w + x) * 4;
        const k = Math.sqrt(Math.min(1, Math.max(0, (mm / 1000 - NEAR) / (FAR - NEAR))));
        image.data.set(mm ? [22 + 216 * k, 38 + 206 * k, 52 + 196 * k, 255] : [0, 0, 0, 255], o);
      }
    to.putImageData(image, 0, 0);
  }, [item, health]);
  if (health !== 'live')
    return (
      <div className="cam gone">
        <div className="notlive">
          <p>{health === 'starting' ? 'Starting depth...' : 'No depth'}</p>
          {health === 'none' && !blind(view) && <Why reading={reading} />}
        </div>
      </div>
    );
  const aspect = (part?.width ?? 640) / (part?.height ?? 400);
  const key = (e: KeyboardEvent) => {
    const way = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    if (!way) return;
    e.preventDefault();
    const inside = (v: number) => Math.min(0.99, Math.max(0.01, v));
    setAt([inside(at[0] + (way[0] ?? 0) * 0.02), inside(at[1] + (way[1] ?? 0) * 0.02)]);
  };
  return (
    <div className="depth">
      <canvas
        ref={canvas}
        className="measure"
        role="img"
        tabIndex={0}
        aria-label="Depth: near is dark, far is light. Click to measure a point; arrow keys move it."
        onKeyDown={key}
        onClick={(e) => {
          const box = e.currentTarget.getBoundingClientRect();
          // the picture fills the box and is cut at two sides
          const k = Math.max(box.width / aspect, box.height);
          setAt([
            0.5 + (e.clientX - box.left - box.width / 2) / (k * aspect),
            0.5 + (e.clientY - box.top - box.height / 2) / k,
          ]);
        }}
      />
      <svg className="over" viewBox={`0 0 ${100 * aspect} 100`} preserveAspectRatio="xMidYMid slice" aria-hidden="true">
        <circle className="mark" cx={at[0] * 100 * aspect} cy={at[1] * 100} r={2.4} strokeWidth={0.7} />
      </svg>
      <div className="scale">
        {NEAR} m<i />
        {FAR} m
      </div>
    </div>
  );
}
export const distanceText = (item: Item | undefined, [x, y]: [number, number]) => {
  const d = item && depthAt(item, x, y);
  return d === undefined ? 'No data' : `${d.toFixed(2)} m`;
};

// ---------------------------------------------------------------- around the robot, front up

const METER = 62; // units of the drawing
function AroundPath({ path }: { path: Path }) {
  if (!path[0] && !path[1]) {
    const s = path[2] > 0 ? -1 : 1;
    return (
      <>
        <path className="pline" d={`M${-s * 22} -10 A24 24 0 0 ${s > 0 ? 1 : 0} ${s * 22} -10`} />
        <path className="phead" d={`M${s * 22} -2 l-6 -9 h12z`} />
      </>
    );
  }
  const list = points(path);
  const [ex, ey] = list[24] ?? [0, 0];
  const [fx, fy] = list[22] ?? [0, 0];
  const turn = (Math.atan2(-(ey - fy), ex - fx) * 180) / Math.PI;
  return (
    <>
      <path
        className="pline"
        d={`M${list.map(([x, y]) => `${(x * METER).toFixed(1)} ${(-y * METER).toFixed(1)}`).join('L')}`}
      />
      <path
        className="phead"
        transform={`translate(${ex * METER} ${-ey * METER}) rotate(${turn})`}
        d="M9 0 L-4 -7 V7Z"
      />
    </>
  );
}
interface AroundProps {
  reading: Reading;
  zoom?: number;
  /** the way it walks, or would walk */
  path?: Path;
  /** walking on a curve that the mouse draws; both tell whether it goes on */
  steer?: { start: (path: Path) => boolean; turn: (path: Path) => boolean; hint: boolean; on: boolean };
}
export function AroundPicture({ reading, zoom = 1, path, steer }: AroundProps) {
  const { info, shape, view } = useApp();
  const drawing = useRef<SVGSVGElement>(null);
  const from = useRef<{ x: number; y: number; going: boolean } | null>(null);
  const health = healthOf(reading, blind(view));
  const scanner = scannerOf(info);
  const nothing = health === 'none' || !reading.item;
  const [unit, setUnit] = useState(1);
  const size = 300 / zoom;
  useEffect(() => {
    const el = drawing.current;
    if (!el) return;
    const watch = new ResizeObserver(() => {
      const r = el.getBoundingClientRect();
      if (r.width) setUnit(size / Math.min(r.width, r.height));
    });
    watch.observe(el);
    return () => watch.disconnect();
  }, [size, nothing]);
  const curve = (e: PointerEvent): Path => {
    const r = drawing.current?.getBoundingClientRect();
    if (!r) return [0, 0, 0];
    const k = size / Math.min(r.width, r.height);
    const x = ((e.clientX - r.left - r.width / 2) * k) / METER;
    const y = -((e.clientY - r.top - r.height / 2) * k - size * 0.067) / METER;
    const len = Math.min(1, Math.hypot(x, y) / 1.6);
    return [len, 0, -Math.atan2(x, Math.max(0.05, y)) * 2 * len];
  };
  // the lidar does not stand in the middle of the robot; its points are drawn from where it stands
  const scan = reading.item && !nothing ? readScan(reading.item) : { points: [] };
  const R = 1400;
  const corner = (a: number) => `${(-Math.sin(a) * R).toFixed(1)} ${(-Math.cos(a) * R).toFixed(1)}`;
  return (
    <div
      className={`aroundbox ${steer ? 'steer' : ''} ${steer?.on ? 'pressed' : ''}`}
      onPointerDown={(e) => {
        if (steer && !e.button && !(e.target as Element).closest('button'))
          from.current = { x: e.clientX, y: e.clientY, going: false };
      }}
      onPointerMove={(e) => {
        const f = from.current;
        if (!steer || !f) return;
        if (!(e.buttons & 1)) from.current = null;
        else if (f.going) {
          if (!steer.turn(curve(e))) from.current = null;
        }
        // walking begins with the drag, not with a click
        else if (Math.hypot(e.clientX - f.x, e.clientY - f.y) > 8) {
          if (!steer.start(curve(e))) {
            from.current = null;
            return;
          }
          f.going = true;
          e.currentTarget.setPointerCapture(e.pointerId);
        }
      }}
      onPointerUp={() => (from.current = null)}
      onPointerLeave={() => (from.current = null)}
    >
      {nothing ? (
        <div className="noscan">
          <p>{health === 'starting' ? 'Starting lidar...' : 'No data'}</p>
          {health === 'none' && !blind(view) && <Why reading={reading} />}
        </div>
      ) : (
        <svg
          ref={drawing}
          className="around"
          viewBox={`${-size / 2} ${-size * 0.567} ${size} ${size}`}
          style={{ '--u': unit } as React.CSSProperties}
          role="img"
          aria-label="What the lidar sees around the robot, front up"
          preserveAspectRatio="xMidYMid meet"
        >
          <defs>
            <pattern
              id="hatch"
              width={9 / zoom}
              height={9 / zoom}
              patternUnits="userSpaceOnUse"
              patternTransform="rotate(45)"
            >
              <path d={`M0 0V${9 / zoom}`} className="hatchline" />
            </pattern>
          </defs>
          {(scanner?.blind ?? []).map(([a, b]) => (
            <path
              key={a}
              className="blind"
              fill="url(#hatch)"
              d={`M0 0L${[0, 0.25, 0.5, 0.75, 1].map((k) => corner(a + (b - a) * k)).join('L')}Z`}
            />
          ))}
          {(zoom < 1 ? [1, 2, 3, 4] : [1, 2]).map((r) => (
            <g key={r}>
              <circle className="rr" r={r * METER} />
              <text className="rt" x={r * METER * 0.71 + 4} y={-r * METER * 0.71}>
                {r} m
              </text>
            </g>
          ))}
          <g className="scan">
            <ScanPoints points={scan.points} item={reading.item} />
          </g>
          <g transform={`scale(${METER / 1000})`} className="me">
            {(shape ? fromAbove(info, shape).legs : []).map(({ slot, spots: [hip], foot }) => (
              <path
                key={slot}
                d={`M${(hip?.at ?? foot).map((v) => v * 1000).join(' ')}L${foot.map((v) => v * 1000).join(' ')}`}
              />
            ))}
            <path d={outlinePath(info, 1000)} />
            <ArmFromAbove />
          </g>
          <g data-path="around">{path && <AroundPath path={path} />}</g>
          {(scanner?.blind ?? []).map(([a, b]) => (
            <text
              key={a}
              className="blindt"
              x={(-Math.sin((a + b) / 2) * 66) / zoom}
              y={(-Math.cos((a + b) / 2) * 66) / zoom}
              textAnchor="middle"
            >
              Blind spot
            </text>
          ))}
        </svg>
      )}
      {health === 'paused' && (
        <div className="notlive">
          <p>
            {scanner?.title ?? 'Lidar'} paused. Last scan {seconds(reading)} s ago.
          </p>
        </div>
      )}
      {steer?.hint && !nothing && <p className="steertext">Drag to walk</p>}
      <p className="low">Lidar can't see stairs or low objects.</p>
    </div>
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
  const at = (far: number) => `${-1000 * (hand.y + far * Math.sin(turn))} ${-1000 * (hand.x + far * Math.cos(turn))}`;
  return <path className="armtop" d={`M${at(0)}L${at(r)}`} />;
}
function ScanPoints({ points: list, item }: { points: [number, number][]; item: Item | undefined }) {
  const { shape } = useApp();
  const [ahead = 0, left = 0] = item ? seatOf(shape, item) : [];
  // ponytail: one path for all points, a circle for each would be drawn anew ten times a second; the frame is level
  const every = Math.max(1, Math.floor(list.length / 360));
  const d = list
    .filter((_, i) => i % every === 0)
    .map(
      ([a, r]) =>
        `M${(-(Math.sin(a) * r + left) * METER).toFixed(1)} ${(-(Math.cos(a) * r + ahead) * METER).toFixed(1)}h.01`,
    )
    .join('');
  return <path d={d} className="dots" />;
}
