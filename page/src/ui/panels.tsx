// The two panels over the picture of Home, the map and the robot: closed and brought back, drawn larger or smaller by their
// corner, and moved to either top corner by their title. The arrow keys do both. This device keeps how they were left.
import { type KeyboardEvent, type PointerEvent, type ReactNode, type RefObject, useCallback, useEffect, useLayoutEffect, useReducer, useRef, useState } from 'react'; // prettier-ignore
import { useApp } from './app.ts';
import { pointerOf } from './controls.ts';
import { Sign } from './signs.tsx';
import './panels.css';

export type PanelName = 'map' | 'robot';
type Corner = 'l' | 'r';
export interface Kept {
  name: PanelName;
  open: boolean;
  corner: Corner;
  /** drawn to this size by its corner */
  w?: number | undefined;
  h?: number | undefined;
  /** the later one waits where there is room for one */
  at: number;
  /** when its size was changed: of two in one corner the later one gets its height */
  sized?: number | undefined;
}
/** In pixels from the top left corner of the stage: what lies under the strip and the line, upright also above the controls. */
export interface Rect {
  left: number;
  right: number;
  top: number;
  bottom: number;
}
export interface Around {
  width: number;
  height: number;
  /** the picture stands above the controls */
  tall: boolean;
  finger: boolean;
  /** a group is open on a phone held sideways: panels and their small buttons wait */
  group: boolean;
  /** what stands in the bottom corners: joysticks with their names, or keys */
  corners: Rect[];
  /** the upper edges of what stands between them */
  middle: number[];
  /** from the left and right edge: beside them a phone has a notch */
  safe: Record<Corner, number>;
  /** of the small buttons */
  chips: Record<PanelName, number>;
}
export interface Spot {
  side: 'left' | 'right';
  inset: number;
  top: number;
}
export interface Places {
  /** height for panels */
  room: number;
  /** no panel has room now */
  wait: boolean;
  /** `most`: how wide it can be here */
  panels: Partial<Record<PanelName, Spot & { width: number; height: number; most: number }>>;
  chips: Partial<Record<PanelName, Spot>>;
  /** the middle of the free place for a note in the picture, and how wide that is; `low`: how far down the panels reach */
  note: { top: number; left: number; width: number; between: boolean; low: number };
}
const LEAST = 88; // of its height
/** Its name and the cross, which is 44 wide under a finger. */
const leastWide = (finger: boolean) => (finger ? 120 : 100);
const STEP = 16; // for one press of an arrow key
const TWO = 120; // the least height of each of two panels in one corner
const TOP = 8;
const NOTE = 62; // what a note with its button takes of an upright picture
const clamp = (v: number, low: number, high: number) => Math.min(Math.max(low, high), Math.max(low, v));

/** Every panel ends 8 above whatever takes a touch below it, and never lies on a joystick or its name. */
export function arrange(list: Kept[], around: Around): Places {
  const { width, height, tall, finger, corners, middle, safe } = around;
  const chipHeight = finger ? 44 : 28;
  const roomTo = (...limits: number[]) => Math.min(height, ...limits) - 8 - TOP;
  // where the joysticks leave too little room above them, as on a phone held sideways, panels begin at their inner edge
  const above = tall ? 0 : roomTo(...corners.map((c) => c.top), ...middle);
  const inside = !tall && above < LEAST;
  const room = tall || inside ? roomTo(...middle) : above;
  const group = around.group || room < 52;
  const wait = room < LEAST || group;
  const byTurn = (a: Kept, b: Kept) => a.at - b.at;
  const first = list.filter((p) => p.open).sort(byTurn)[0];
  const places: Places = { room, wait, panels: {}, chips: {}, note: { top: TOP, left: width / 2, width: width - 16, between: false, low: TOP } };
  const taken = { l: 0, r: 0 };
  for (const corner of ['l', 'r'] as const) {
    const side = corner === 'l' ? 'left' : 'right';
    const reach = (c: Rect) => (corner === 'l' ? c.right : width - c.left); // from this edge to the inner side
    const beside = corners.filter((c) => (corner === 'l' ? c.left < width / 2 : c.right > width / 2));
    const inset = inside ? Math.max(0, ...beside.map(reach)) : 0;
    const base = inset ? inset + 2 : safe[corner];
    const mine = list.filter((p) => p.corner === corner).sort(byTurn);
    let shown = wait ? [] : mine.filter((p) => p.open && (!tall || p === first));
    if (shown.length === 2 && (room - 8) / 2 < TWO) shown = shown.slice(0, 1);
    // upright the middle of the picture stays free beside it
    const fits = (v: number) => clamp(v, leastWide(finger), tall ? width / 2 - 14 : width * 0.47 - inset);
    const wide = (p: Kept) => fits(p.w ?? clamp(width * 0.2, finger ? 180 : 160, 280));
    const high = (p: Kept) => p.h ?? wide(p) * 0.8 + 28;
    // one below the other: the one whose size was changed last gets its height, and the other what is left
    const most = (p: Kept): number => {
      const other = shown.find((q) => q !== p);
      if (!other) return room;
      const first = (p.sized ?? 0) - (other.sized ?? 0);
      const its = first > 0 ? Math.min(TWO, high(other)) : first < 0 ? clamp(high(other), LEAST, most(other)) : Math.min((room - 8) / 2, high(other));
      return room - 8 - its;
    };
    let [x, y] = [0, TOP];
    for (const p of shown) {
      const w = wide(p);
      const h = clamp(high(p), LEAST, most(p));
      places.panels[p.name] = { side, inset: base, top: y, width: w, height: h, most: fits(width) };
      y += h + 8;
      x = Math.max(x, w + 6);
      places.note.low = Math.max(places.note.low, y);
    }
    let cx = inset && x ? base + x : safe[corner] + (inset ? 0 : x);
    for (const p of group ? [] : mine.filter((p) => !shown.includes(p))) {
      const w = around.chips[p.name];
      const [left, right] = corner === 'l' ? [cx, cx + w] : [width - cx - w, width - cx];
      const hit = corners.find((c) => left < c.right && c.left < right && TOP + chipHeight + 8 > c.top && TOP < c.bottom);
      if (hit) cx = Math.max(cx, reach(hit) + 2);
      places.chips[p.name] = { side, inset: cx, top: TOP };
      cx += w + 6;
      places.note.low = Math.max(places.note.low, TOP + chipHeight + 8);
    }
    // upright the note stands at the lower edge of the picture: a panel reaches down to it, a small button only in a very low one
    taken[corner] = tall && first && !wait ? (x ? base + x : 0) : Math.max(x ? base + x : 0, cx);
  }
  const free = width - taken.l - taken.r - 24;
  if (tall ? places.note.low > height - NOTE : free >= 170)
    places.note = { ...places.note, between: true, left: taken.l + 12 + free / 2, width: free };
  else places.note.top = places.note.low;
  return places;
} // prettier-ignore

/** Before all others: where there is room for one panel, the one that came first is shown. */
const foremost = (list: Kept[]) => Math.min(0, ...list.map((p) => p.at)) - 1;
/**
 * What dragging by the title, and its arrow keys, change: a panel goes to the other corner; without room for two there, they change
 * places, and the one that was moved stays in sight. Where both fit, who came later lies below.
 */
export function moved(list: Kept[], name: PanelName, { tall, room }: { tall: boolean; room: number }, now: number): Kept[] {
  const from = list.find((p) => p.name === name)?.corner;
  const other = list.find((p) => p.name !== name && p.open && p.corner !== from);
  const crowded = tall || (room - 8) / 2 < TWO;
  const over = (p: Kept): Kept => ({ ...p, corner: p.corner === 'l' ? 'r' : 'l' });
  return list.map((p) =>
    p.name === name ? { ...over(p), at: crowded ? foremost(list) : now } : crowded && p === other ? over(p) : p,
  );
} // prettier-ignore

const keyOf = (name: PanelName) => `panel ${name}`;
/** On a phone both start closed: with four joysticks the picture has little room to give. */
function load(): Kept[] {
  const phone = matchMedia('(pointer: coarse)').matches && Math.min(innerWidth, innerHeight) <= 500;
  return (['map', 'robot'] as const).map((name) => {
    const fresh: Kept = { name, open: !phone, corner: name === 'map' ? 'l' : 'r', at: 0 };
    try {
      return { ...fresh, ...(JSON.parse(localStorage.getItem(keyOf(name)) ?? '{}') as Partial<Kept>), name };
    } catch {
      return fresh;
    }
  });
}

/** Where everything stands now. It is measured after every drawing and when a size changes, and drawn again only for a change. */
export function usePanels(homeRef: RefObject<HTMLElement | null>, only: PanelName[], tall: boolean, group: boolean) {
  const [list, setList] = useState(load);
  const latest = useRef(list); // what comes next builds on it, also when a busy browser has not drawn it yet
  const [around, setAround] = useState<Around>();
  const shown = only.join();
  const look = () => {
    const el = homeRef.current;
    const stage = el?.querySelector('.sight')?.getBoundingClientRect();
    if (!el || !stage) return;
    const all = (what: string) => [...el.querySelectorAll(what)].filter((e) => e.getClientRects().length);
    const corners = all('.stick, .inCorner').map((e): Rect => {
      const r = e.getBoundingClientRect();
      const name = e.querySelector('.name')?.getBoundingClientRect() ?? r; // it may be wider than the ring
      return {
        left: Math.min(r.left, name.left) - 6 - stage.left,
        right: Math.max(r.right, name.right) + 6 - stage.left,
        top: Math.min(r.top, name.top) - 2 - stage.top,
        bottom: r.bottom - stage.top,
      };
    });
    const middle = all('.trays > .group:not(.inCorner), .rows, .next').map((e) => e.getBoundingClientRect().top - stage.top);
    const dash = getComputedStyle(el.querySelector('.dash') ?? el);
    const safe = (v: string) => Math.max(8, parseFloat(v) - 4);
    const chip = (name: PanelName) => el.querySelector<HTMLElement>(`.panchip[data-panel="${name}"]`)?.offsetWidth ?? 90;
    const now: Around = {
      width: stage.width, height: stage.height, tall, group, corners, middle,
      finger: matchMedia('(pointer: coarse)').matches,
      safe: { l: safe(dash.paddingLeft), r: safe(dash.paddingRight) },
      chips: { map: chip('map'), robot: chip('robot') },
    };
    setAround((was) => (JSON.stringify(was) === JSON.stringify(now) ? was : now));
  }; // prettier-ignore
  useLayoutEffect(look);
  const [, again] = useReducer((n: number) => n + 1, 0);
  useEffect(() => {
    const watch = new ResizeObserver(again);
    for (const el of homeRef.current ? [homeRef.current, ...homeRef.current.children] : []) watch.observe(el);
    return () => watch.disconnect();
  }, [homeRef]);
  const mine = list.filter((p) => shown.includes(p.name));
  const places = around && arrange(mine, around);
  const keep = useCallback((next: Kept[], stored = true) => {
    if (stored) for (const { name, ...rest } of next) localStorage.setItem(keyOf(name), JSON.stringify(rest));
    latest.current = next;
    setList(next);
  }, []);
  const change = (name: PanelName, to: Partial<Kept>, stored = true) =>
    keep(latest.current.map((p) => (p.name === name ? { ...p, ...to } : p)), stored); // prettier-ignore
  return { list: mine, around, places, change, move: (name: PanelName) => keep(moved(latest.current, name, { tall, room: places?.room ?? 0 }, Date.now())) }; // prettier-ignore
}
export type Panels = ReturnType<typeof usePanels>;

/** A panel, or its small button where it is closed or waits. */
export function Panel({ name, title, what, chip, said, age, link, panels, children }: {
  name: PanelName;
  title: string;
  /** in the names of its buttons */
  what: string;
  /** on its small button, and what that says to who does not see it */
  chip: string;
  said?: string | undefined;
  /** how old it is, without a connection */
  age: string;
  link?: { text: string; act: () => void };
  panels: Panels;
  children: (width: number) => ReactNode;
}) {
  const { live } = useApp();
  const { list, places, around, change, move } = panels;
  const drag = useRef<{ from: string; x: number; y: number; w: number; h: number }>(undefined);
  const [off, setOff] = useState<readonly [number, number]>();
  const is = list.find((p) => p.name === name);
  if (!is || !places || !around) return null;
  const small = places.chips[name];
  if (small)
    return (
      <button type="button" className="panchip" data-panel={name} style={{ [small.side]: small.inset, top: small.top }}
        aria-label={said ? `Show ${what}. ${said}` : `Show ${what}`}
        onClick={() => {
          if (places.wait) live.note('Not enough room for this panel');
          else change(name, { open: true, at: foremost(list) });
        }}>
        {chip}
      </button>
    );
  const at = places.panels[name];
  if (!at) return null;
  /** how far its left edge is from that of the stage, and which way its corner is drawn to make it wider */
  const left = at.side === 'left' ? at.inset : around.width - at.inset - at.width;
  const out = is.corner === 'l' ? 1 : -1;
  const resize = (w: number, h: number, stored = true) => {
    change(name, { w: Math.max(leastWide(around.finger), w), h: Math.max(LEAST, h), sized: Date.now() }, stored);
  };
  /** What an arrow key does here; it drives nothing meanwhile. */
  const arrows = (e: KeyboardEvent, act: (x: number, y: number) => void) => {
    const keys: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
    const way = keys[e.key];
    if (!way || e.ctrlKey || e.metaKey || e.altKey) return;
    e.preventDefault();
    e.stopPropagation();
    act(...way);
  };
  const begin = (e: PointerEvent<HTMLElement>) => {
    if (e.button || drag.current) return false;
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { from: pointerOf(e), x: e.clientX, y: e.clientY, w: at.width, h: at.height };
    return true;
  };
  const by = (e: PointerEvent) => (drag.current?.from === pointerOf(e) ? drag.current : undefined);
  const end = () => {
    drag.current = undefined;
    setOff(undefined);
  };
  return (
    <section className={`pan ${off ? 'moving' : ''} ${age ? 'old' : ''} ${around.finger && at.width < 160 ? 'tight' : ''}`} aria-label={title === 'Map' ? 'Lidar map' : 'Robot model'}
      data-panel={name} data-corner={is.corner}
      style={{ [at.side]: at.inset, top: at.top, width: at.width, height: at.height, transform: off && `translate(${off[0]}px, ${off[1]}px)` }}>
      <header
        onPointerDown={(e) => {
          if (!(e.target as Element).closest('button') && begin(e)) setOff([0, 0]);
        }}
        onPointerMove={(e) => {
          const from = by(e);
          // it stays in the picture, so it never lies over STOP
          if (from) setOff([
            clamp(e.clientX - from.x, -left, around.width - at.width - left),
            clamp(e.clientY - from.y, -at.top, around.height - at.height - at.top),
          ]);
        }}
        onPointerUp={(e) => {
          const from = by(e);
          if (!from) return;
          const corner = left + e.clientX - from.x + at.width / 2 < around.width / 2 ? 'l' : 'r';
          end();
          if (corner !== is.corner) move(name);
        }}
        onMouseDown={(e) => { e.preventDefault(); }} // the keys go on driving after it
        onLostPointerCapture={end}>
        <i className="take" title="Drag to move" role="slider" tabIndex={0} aria-label={`Position of the ${what}`}
          aria-valuemin={0} aria-valuemax={1} aria-valuenow={is.corner === 'l' ? 0 : 1} aria-valuetext={is.corner === 'l' ? 'Left' : 'Right'}
          onKeyDown={(e) => { arrows(e, (x) => { if (x === out) move(name); }); }} />
        <b>{title}{age && <small> {age}</small>}</b>
        {link && at.width >= (around.finger ? 260 : 200) && (
          <button type="button" className="word" onClick={link.act}>{link.text}<i className="chev" /></button>
        )}
        <button type="button" aria-label={`Close ${what}`} title="Close" onClick={() => { change(name, { open: false }); }}>
          <Sign name="cross" />
        </button>
      </header>
      {children(at.width)}
      <i className="grip" title="Drag to resize" role="slider" tabIndex={0} aria-label={`Size of the ${what}`}
        aria-valuemin={leastWide(around.finger)} aria-valuemax={Math.round(at.most)} aria-valuenow={Math.round(at.width)}
        aria-valuetext={`${Math.round(at.width)} by ${Math.round(at.height)}`}
        onKeyDown={(e) => { arrows(e, (x, y) => { resize(at.width + out * x * STEP, at.height + y * STEP); }); }}
        onMouseDown={(e) => { e.preventDefault(); }}
        onPointerDown={begin}
        onPointerMove={(e) => {
          const from = by(e);
          if (from) resize(from.w + out * (e.clientX - from.x), from.h + e.clientY - from.y, false);
        }}
        onLostPointerCapture={() => {
          end();
          change(name, {});
        }} />
    </section>
  );
} // prettier-ignore
