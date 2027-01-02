// The live picture of the camera. The lidar's is in map.tsx. An old picture never passes for a live one.
import { useEffect, useState } from 'react';
import type { RobotInfo } from '../contract/http.ts';
import type { Lens } from '../contract/sensors.out.ts';
import { landing, linesOf } from '../robot/hand.ts';
import { angle, measured } from '../robot/moves.ts';
import { follow, type Item, type Mark, readScan, type Reading, things } from '../robot/sensors.ts';
import { inward, place, type Shape, type Turn, type Vec } from '../robot/shape.ts';
import { LOOK, placesOf, type Way } from '../robot/way.ts';
import { blind, whyNothing } from '../robot/words.ts';
import { type App, useApp } from './app.ts';
import type { Mark as FloorMark } from './mark.ts';
import { MarkDrawn } from './pickup.tsx';
import { Sign } from './signs.tsx';
import './pictures.css';

/** live: fresh; paused: its last item is shown with its age; none: there is nothing to show. */
export type Health = 'live' | 'paused' | 'none' | 'starting';
/** `every`: milliseconds between two items, where they are asked for less than ten times a second. */
export function healthOf(reading: Reading, blinded: boolean, every = 0): Health {
  if (blinded) return reading.item ? 'paused' : 'none'; // what was seen last stays, with its age
  if (reading.age === undefined) return reading.error && reading.error !== 'no_data' ? 'none' : 'starting';
  return reading.age > 10 ? 'none' : reading.age > 1 + every / 1000 ? 'paused' : 'live';
}
export function Why({ reading, of = 'Sensor' }: { reading: Reading; of: string | undefined }) {
  const why = whyNothing(reading.error, of);
  return why ? <p>{why}</p> : null;
}
export const seconds = (reading: Reading) => Math.round(reading.age ?? 0);

export const cameraOf = (info: RobotInfo) => info.sensors.find((s) => s.kinds.includes('color'));
let last: { item: Item; mark: Mark | undefined } | undefined;
/** The mark of this scan, the same for all who ask: it follows from the scan before, and from the legs as they were then. */
export function nearestTo({ info, shape, state }: Pick<App, 'info' | 'shape' | 'state'>, item: Item): Mark | undefined {
  if (last?.item !== item) {
    const now = measured(info, state);
    const ordered = Object.fromEntries(info.joints.map(({ name }) => [name, angle(info, state, name) ?? NaN]));
    const feetOf = (s: Shape) =>
      [{ ...ordered, ...now }, ordered].map((q) => linesOf(s, info, q).flatMap((leg) => leg.slice(-1)));
    const feet = shape && state?.posture === 'standing' ? feetOf(shape) : [];
    const points = things(readScan(item), info.outline, item.head.frame, shape, now, feet);
    last = { item, mark: follow(last?.mark, points, item.head.taken, info.max_speed) };
  }
  return last.mark;
}
export const scannerOf = (info: RobotInfo) => info.sensors.find((s) => s.kinds.includes('scan'));

// ---------------------------------------------------------------- where a walk leads

export const front = (info: RobotInfo) => Math.max(0, ...info.outline.map(([x]) => x));
const FAR_WAY = 1.5; // meters
const LANE = 0.13; // meters from the middle of the way to each of its lines

/** Where the camera sees a point of the body's axes, as a path has it; nothing for one that is nearer than `near`. */
function seenAt(eye: { at: Vec; turn: Turn }, lens: Lens, point: Vec, near: number): string[] {
  const v = inward(eye, point);
  return v[2] < near
    ? []
    : [`${((lens.fx * v[0]) / v[2] + lens.cx).toFixed(1)} ${((lens.fy * v[1]) / v[2] + lens.cy).toFixed(1)}`];
}
/** Where the open jaws will come down, while the hand points at the floor. */
function Landing({ lens, frame }: { lens: Lens; frame: string }) {
  const { info, shape, state, controls } = useApp();
  const body = controls.standsNow();
  const eye = shape && place(shape, measured(info, state)).get(frame);
  if (!shape || !controls.hand || !body || !eye) return null;
  const lines = landing(controls.hand, info, shape, measured(info, state), body).map((line) =>
    line.flatMap((p) => seenAt(eye, lens, p, 0.02)),
  );
  if (!lines.length || lines.some((line) => line.length < 2)) return null;
  const d = lines.map((line) => `M${line.join('L')}`).join('');
  return (
    <g data-path="jaws">
      <path className="under" d={d} />
      <path d={d} />
    </g>
  );
}

/** The way of the robot's front on the floor as the camera sees it, from the lens, the arm and the height of the body. */
function FloorWay({
  way,
  info,
  shape,
  angles,
  item,
  frame,
}: {
  way: Way;
  info: RobotInfo;
  shape: Shape;
  angles: Record<string, number>;
  item: Item;
  frame: string;
}) {
  const lens = item.parts.get('color')?.part.lens;
  const places = place(shape, angles);
  const eye = places.get(frame);
  if (!lens || !eye || way[0] <= 0) return null;
  const floor = Math.min(...[...places.values()].map((p) => p.at[2]));
  const pixel = (right: number, ahead: number) => seenAt(eye, lens, [ahead, -right, floor], 0.12);
  const nose = front(info);
  // The camera sees no floor before the robot's feet: a walk without an end is drawn on, as far as this or half round.
  const seen: Way =
    way[3] < LOOK ? way : [way[0], way[1], way[2], Math.min(FAR_WAY / way[0], Math.PI / Math.abs(way[2]))];
  const side = (s: number) =>
    placesOf(seen).flatMap(([x, y, a]) =>
      pixel(s * LANE * Math.cos(a) - y - nose * Math.sin(a), x + nose * Math.cos(a) + s * LANE * Math.sin(a)),
    );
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

/** Nothing of it is cut off. `mark`: something is picked up, and this says where. */
export function CameraPicture({
  reading,
  way,
  mark,
}: {
  reading: Reading;
  way: Way | undefined;
  mark?: FloorMark | undefined;
}) {
  // prettier-ignore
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
          <img src={url} alt="Live video" />
          <svg className="over" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="xMidYMid meet" aria-hidden="true">
            {way && health === 'live' && shape && reading.item && camera && (
              <FloorWay
                way={way}
                info={info}
                shape={shape}
                angles={measured(info, state)}
                item={reading.item}
                frame={camera.frame}
              />
            )}
            {health === 'live' && mark ? (
              <MarkDrawn mark={mark} wide={w} />
            ) : (
              health === 'live' && part?.lens && camera && <Landing lens={part.lens} frame={camera.frame} />
            )}
            <path className="aim" d={`M${w / 2} ${h / 2 - w / 46}v${w / 23}M${w / 2 - w / 46} ${h / 2}h${w / 23}`} />
          </svg>
        </>
      )}
      {!(health === 'live' && shown) && (
        <div className="notlive">
          <p>
            {health === 'starting' || health === 'live'
              ? 'Starting video...'
              : health === 'paused'
                ? `Video paused. Last frame ${seconds(reading)} s ago.`
                : 'No video'}
          </p>
          {(health === 'paused' || health === 'none') && !blind(view) && (
            <>
              <Why reading={reading} of={camera?.title} />
              <p>
                <Sign name="spin" /> Retrying...
              </p>
            </>
          )}
        </div>
      )}
    </div>
  );
}
