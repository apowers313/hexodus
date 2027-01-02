// The robot in three dimensions as one thing that a screen puts into itself: the picture, turning and enlarging it,
// pointing at a part, and the handle that leads the hand. It belongs to no framework and knows no connection: a screen
// gives it what the robot says and is told what somebody did. Keys do nothing here, because keys drive the robot.
import type { RobotInfo } from '../contract/http.ts';
import type { State } from '../contract/live.out.ts';
import {
  aimAt, type Aim, type Angles, type Around, chain, DEG, type Hand, handOf, landing, lead, leans, standing, tipOf,
} from '../robot/hand.ts'; // prettier-ignore
import {
  dragged, type Eye, FIRST, firstEye, inSight, looksOther, type Model, modelOf, nearer, type Part, partAt, seenAt, turned,
} from '../robot/model.ts'; // prettier-ignore
import { angle } from '../robot/moves.ts';
import { Clock, LAG, Play, READ } from '../robot/play.ts';
import { inward, outward, place as placed, type Shape, type Vec } from '../robot/shape.ts';
import { jointTitle, lower } from '../robot/words.ts';
import { type Color, type Colors, draw, FRONT, type Paint } from './scene.ts';

/** What the picture shows. */
export interface Shows {
  info: RobotInfo;
  shape: Shape | undefined;
  /** undefined: nobody knows where the robot is, and nothing is drawn */
  state: State | undefined;
  colors: Colors;
  /** `none`: a value that nobody knows */
  paintOf: (part: Part) => Paint | Color | 'none';
  /** the joint whose servo has a line round it. Where others hide that servo they turn pale, and it is seen through them */
  chosen?: string;
  /** whether the hand can be led: '' yes, a sentence says why not, undefined: there is no handle */
  hand?: string;
  /** for a small panel: no floor, no word, and the robot fills the picture from every side. Nobody enlarges it. Turned, it goes
   * back to its first side when nobody has touched it for a while, or after a double press */
  small?: boolean;
  /** what is under the mouse gets the line, too */
  points?: boolean;
}
/** Where the hand shall go next, as `Controls.dragTo` takes it: a piece of the way ahead of the robot's own arm. */
export interface Led extends Required<Aim> {
  /** the arm at the end of the way, as it is drawn see-through */
  joints: Angles;
  /** why it goes no farther; empty when nothing bars it */
  why: string;
}
/** What somebody did with it. `by`: the finger or the mouse that does it. */
export interface Tells {
  /** returns what the part is called, which shows beside the mouse */
  point?: (part: Part | undefined) => string | undefined;
  press?: (part: Part | undefined) => void;
  /** how far the hand is tilted from where its arc has it, in an arm that stands so */
  pointing: (arm: Angles) => number;
  /** returns false when the robot cannot be led now: that ends it */
  lead?: (to: Led, by: PointerEvent, first: boolean) => boolean;
  /**
   * The bead on the ring turns the wrist, the bead on the arc tilts the hand about the point between its jaws: to this
   * angle, in radians. Returns false when the robot cannot be led now: that ends it.
   */
  turn?: (to: { what: Turns; to: number }, by: PointerEvent, first: boolean) => boolean;
  /** the finger that led the hand is up, or was taken away: the arm stops where it is */
  let?: (by: PointerEvent) => void;
  refused?: (why: string) => void;
  /** another model, or another side of it, is shown */
  drawn?: (model: Model | undefined, eye: Eye | undefined) => void;
  /** the browser cannot show it, or not any more */
  lost: () => void;
}

type Turns = 'wrist' | 'tilt';
const ROUND = 0.055; // meters from the point between the jaws to the ring that turns the wrist: outside the open jaws
const AROUND = 36; // pixels, at least, from that point to the ring as it is seen: ball and bead are then a finger apart
const PAST = 0.03; // meters from the tip of the gripper to the handle, so that the handle hides nothing
const BESIDE = 40; // pixels, at least, from the tip to the middle of the handle: in a small picture 0.03 m is nothing
const INSIDE = 30; // pixels that the middle of the handle keeps from every edge of the picture
/** Degrees from the hand's own line to where the handle stands: beside the hand, where there is no room ahead of it. */
const SIDES = [0, 45, -45, 90, -90, 135, -135, 180];
const AHEAD = 0.03; // meters that the robot's arm is led along the way, so that it goes round what the way goes round
const TIRED = 6; // milliseconds of a picture that the arm's way may take to work out
const SEEN = { little: 0.25, enough: 0.4 }; // of the chosen servo: between them nothing changes, so nothing flickers
const REST = 1; // seconds after the last report of a movement: then nothing is drawn until the next
const BACK = { after: 10_000, takes: 400, twice: 400 }; // milliseconds: a small picture that was turned, and a double press
const NEAR = 14; // pixels: a servo this close to a finger is meant

function put<K extends keyof HTMLElementTagNameMap>(into: HTMLElement, tag: K, name: string): HTMLElementTagNameMap[K] {
  const made = document.createElement(tag);
  made.className = name;
  into.append(made);
  return made;
}
/** Whether this is what `why` speaks of: the servo at its limit, or what the hand would hit. */
export function bars(info: RobotInfo, why: string, part: Part): boolean {
  if (!why) return false;
  if (part.servo !== undefined) return why.startsWith(`${jointTitle(info, part.servo)} is at its limit`);
  const leg = info.legs.find((l) => why.endsWith(`the ${lower(l.title)} leg`));
  if (leg) return leg.joints.some((joint) => part.link.startsWith(joint)) && part.look === 'metal';
  return why.startsWith('The hand would hit') && part.look === 'metal' && !part.link.includes('_');
}

/** Puts it into `host`, which has a size of its own. Throws when the browser has no WebGL. */
export function robot3d(host: HTMLElement, tells: Tells) {
  const stage = put(host, 'div', 'stage');
  stage.setAttribute('role', 'img');
  stage.setAttribute('aria-label', 'Robot model');
  const ahead = put(host, 'span', 'ahead');
  ahead.textContent = 'Front';
  ahead.hidden = true; // until the robot is drawn
  const lines = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  lines.setAttribute('class', 'handlines');
  lines.innerHTML = '<path class="drop"/><path class="jaws"/><path class="tether"/><path class="stem"/><path class="ring"/><path class="arc"/>'; // prettier-ignore
  const [drop, jaws, tether, stem, round, bow] = lines.children;
  host.append(lines);
  const grip = put(host, 'div', 'handgrip');
  grip.setAttribute('role', 'img');
  const beads = { wrist: put(host, 'div', 'handbead wrist'), tilt: put(host, 'div', 'handbead tilt') };
  beads.wrist.setAttribute('aria-label', 'Wrist turn');
  beads.tilt.setAttribute('aria-label', 'Hand tilt');
  for (const bead of Object.values(beads)) bead.setAttribute('role', 'img');
  const picture = draw(stage, tells.lost);

  let shows: Shows | undefined;
  let model: Model | undefined;
  /** the robot as it is drawn: a moment before the last report, which `shows` has */
  let drawn: State | undefined;
  const play = new Play();
  const clock = new Clock();
  let until = 0; // milliseconds of this page: as long is the movement played
  let hand: Hand | undefined;
  let wide = 0; // as many times as high; 0 before it is known
  /** the view that fits the robot; `first` is the same, gone back as far as the handle needs just now */
  let fitted: Eye | undefined;
  let first: Eye | undefined;
  /** where the handle stands, of SIDES: while the hand is led it stays there */
  let side = 0;
  let own: Eye | undefined;
  /** from where a small picture is seen, once somebody has turned it, and the way back from there */
  let aside: Pick<Eye, 'around' | 'above'> | undefined;
  let glide: { from: Pick<Eye, 'around' | 'above'>; began: number } | undefined;
  let back: ReturnType<typeof setTimeout> | undefined;
  let pressed = -Infinity;
  let over: Part | undefined;
  let hidden = false;
  /** the fingers that turn the picture; a second one enlarges it */
  const turns = new Map<number, { x: number; y: number; far: boolean }>();
  /** the one that leads the hand. `off`: from it to the tip. `trim`: how far the hand is tilted from its arc */
  let led: { by: PointerEvent; off: Vec; at: Vec; trim: number; q: Angles; way: Angles[]; to: string; why: string; around: Around } | undefined; // prettier-ignore
  /** the one on a bead, and the angle it asks for */
  let turning: { by: PointerEvent; what: Turns; to: number; off: [number, number] } | undefined;
  let frame = 0;

  const eyeNow = () => own ?? first;
  const spotOf = (e: PointerEvent | MouseEvent) => {
    const r = stage.getBoundingClientRect();
    return [(2 * (e.clientX - r.left)) / r.width - 1, 1 - (2 * (e.clientY - r.top)) / r.height] as const;
  };
  const pixels = (point: Vec, eye = eyeNow()) => {
    const at = eye && seenAt(eye, wide, point);
    return at && ([(stage.clientWidth * (1 + at[0])) / 2, (stage.clientHeight * (1 - at[1])) / 2] as const);
  };
  /** Where the handle stands: past the tip of the gripper, and far enough from it that the gripper is seen. */
  const gripAt = (eye = eyeNow()) => {
    if (!hand || !drawn || !model || shows?.hand === undefined) return undefined;
    const q = led?.q ?? armNow(drawn);
    const tip = outward(model.body, tipOf(hand, q, PAST));
    const [end, far] = [pixels(outward(model.body, tipOf(hand, q)), eye), pixels(tip, eye)];
    if (!end || !far) return { tip, end, at: far, way: side, fits: !!far };
    const [dx, dy] = [far[0] - end[0], far[1] - end[1]];
    const ahead = Math.hypot(dx, dy) > 1 ? Math.atan2(dy, dx) : -Math.PI / 2;
    const long = Math.max(BESIDE, Math.hypot(dx, dy));
    const [w, h] = [stage.clientWidth, stage.clientHeight];
    const stand = (way: number) => {
      const a = ahead + (way * Math.PI) / 180;
      const from = way ? BESIDE : long;
      const at = [end[0] + Math.cos(a) * from, end[1] + Math.sin(a) * from] as const;
      return { way, at, room: Math.min(at[0], w - at[0], at[1], h - at[1]) - INSIDE };
    };
    // where it stands already it stays until there is no room any more; elsewhere it needs a little more, so it never flickers
    const spot = led ? stand(side) : SIDES.map(stand).find((s) => s.room >= (s.way === side ? 0 : 4));
    const { way, at, room } = spot ?? stand(0);
    return { tip, end, at, way, fits: room >= 0 || w < 4 * INSIDE || h < 4 * INSIDE };
  };
  /** The eye goes back until the handle is whole inside the picture: what cannot be seen cannot be taken. */
  const keepHand = (eye: Eye): Eye => {
    let kept = eye;
    for (let step = 0; step < 40 && gripAt(kept)?.fits === false; step++) kept = { ...kept, far: kept.far * 1.04 };
    return kept;
  };
  /** What a pointer means: what it is on, and for a finger the servo beside it. */
  const under = (e: PointerEvent): Part | undefined => {
    const eye = eyeNow();
    if (!model || !eye) return undefined;
    const at = spotOf(e);
    const part = partAt(model, eye, wide, at);
    if (part?.servo !== undefined || e.pointerType === 'mouse') return part;
    for (const far of [NEAR / 2, NEAR])
      for (let i = 0; i < 8; i++) {
        const [x, y] = [far * Math.cos((i * Math.PI) / 4), far * Math.sin((i * Math.PI) / 4)];
        const beside = partAt(model, eye, wide, [at[0] + (2 * x) / stage.clientWidth, at[1] + (2 * y) / stage.clientHeight]);
        if (beside?.servo !== undefined) return beside;
      }
    return part;
  }; // prettier-ignore
  const title = (joint: string) => jointTitle(shows?.info as RobotInfo, joint);
  const armNow = (state: State): Angles =>
    Object.fromEntries(
      (shows?.info.joints ?? []).map((j) => [j.name, angle(shows?.info as RobotInfo, state, j.name) ?? 0]),
    );

  /**
   * The ring round the hand, on which a bead turns the wrist, and the arc through the wrist, on which a bead tilts the hand
   * about the point between its jaws: every angle that can be asked for with its place, in the axes of the picture.
   */
  let known: { of: string; ring: [number, Vec][]; arc: [number, Vec][]; middle: Vec; wrist: number; tilt: number } | undefined; // prettier-ignore
  const handles = () => {
    const { shape, info } = shows ?? {};
    const arm = hand;
    if (!arm || !drawn || !model || !shape || !info || shows?.hand === undefined) return undefined;
    const q = led?.q ?? armNow(drawn);
    const names = [arm.yaw, ...arm.tilts, arm.roll ?? ''];
    const of = JSON.stringify([names.map((n) => (q[n] ?? 0).toFixed(3)), model.body]);
    if (known?.of === of) return known;
    const c = chain(arm, q);
    const yaw = q[arm.yaw] ?? 0;
    const seen = (r: number, z: number, aside: Vec = [0, 0, 0]): Vec =>
      outward((model as Model).body, [arm.x + r * Math.cos(yaw) + aside[0], arm.y + r * Math.sin(yaw) + aside[1], z + aside[2]]); // prettier-ignore
    // the line from jaw to jaw as the wrist has it now, and a quarter turn on: between them lies every other turn
    const link = shape.joints.find((j) => j.name === arm.roll)?.child ?? '';
    const jawAt = (roll: number): Vec | undefined => {
      const palm = placed(shape, { ...q, [arm.roll ?? '']: roll }).get(link);
      return palm && (outward(palm, [0, 1, 0]).map((v, k) => v - (palm.at[k] ?? 0)) as Vec);
    };
    const wrist = q[arm.roll ?? ''] ?? 0;
    const [a, b] = [jawAt(wrist), jawAt(wrist + Math.PI / 2)];
    const [low, high] = arm.limits[arm.roll ?? ''] ?? [0, 0];
    const ringed: [number, Vec][] = [];
    if (a && b && arm.roll)
      for (let roll = low; roll <= high + 1e-6; roll += Math.min(3 * DEG, Math.max(1e-3, high - low))) {
        const [cos, sin] = [Math.cos(roll - wrist), Math.sin(roll - wrist)];
        ringed.push([roll, seen(c.tip.r, c.tip.z, [0, 1, 2].map((k) => ROUND * ((a[k] ?? 0) * cos + (b[k] ?? 0) * sin)) as Vec)]); // prettier-ignore
      }
    const around = standing(shape, info, q);
    const [least, most] = around ? leans(arm, q, around) : [c.f, c.f];
    const long = arm.parts[2];
    const arced: [number, Vec][] = [];
    for (let f = least; f <= most + 1e-6; f += 2 * DEG) arced.push([f, seen(c.tip.r - long * Math.sin(f), c.tip.z - long * Math.cos(f))]); // prettier-ignore
    known = { of, ring: ringed, arc: arced, middle: seen(c.tip.r, c.tip.z), wrist, tilt: c.f };
    return known;
  };
  type Seen = [angle: number, at: readonly [number, number]][];
  /** The same in the pixels of the picture. The ring is never smaller than a finger can lead a bead round it. */
  const tracks = () => {
    const all = handles();
    if (!all) return undefined;
    const flat = (track: [number, Vec][]): Seen => track.flatMap(([angle, p]) => { const at = pixels(p); return at ? [[angle, at] as Seen[number]] : []; }); // prettier-ignore
    const [middle, ring] = [pixels(all.middle), flat(all.ring)];
    const far = Math.max(1, ...ring.map(([, p]) => Math.hypot(p[0] - (middle?.[0] ?? 0), p[1] - (middle?.[1] ?? 0))));
    const more = middle ? Math.max(1, AROUND / far) : 1;
    const grown: Seen = ring.map(([angle, p]) => [angle, [(middle?.[0] ?? 0) + (p[0] - (middle?.[0] ?? 0)) * more, (middle?.[1] ?? 0) + (p[1] - (middle?.[1] ?? 0)) * more]]); // prettier-ignore
    return { wrist: { is: all.wrist, track: grown }, tilt: { is: all.tilt, track: flat(all.arc) } };
  };
  /** The place of an angle on the ring or the arc: the nearest one that can be asked for. */
  const onTrack = (track: Seen, angle: number) =>
    track.reduce<Seen[number] | undefined>((best, now) => (!best || Math.abs(now[0] - angle) < Math.abs(best[0] - angle) ? now : best), undefined)?.[1]; // prettier-ignore

  /** The arm as it will stand: what of the model is elsewhere than now. */
  const ghostOf = (q: Angles): Part[] => {
    if (!shows?.shape || !drawn || !model) return [];
    const { info, shape } = shows;
    const { measured } = drawn;
    const then = modelOf(info, shape, { ...drawn, measured: info.joints.map((j, i) => (j.direct ? (q[j.name] ?? null) : (measured[i] ?? null))) }); // prettier-ignore
    return (then?.parts ?? []).filter((p, i) => {
      const is = model?.parts[i];
      return !!is && (Math.hypot(...p.at.map((v, k) => v - (is.at[k] ?? 0))) > 0.004 || p.turn.some((row, k) => row.some((v, n) => Math.abs(v - (is.turn[k]?.[n] ?? 0)) > 0.04))); // prettier-ignore
    });
  };
  const place = (el: HTMLElement, at: readonly [number, number] | undefined) => {
    el.hidden = !at;
    // in percent, so that it stays inside the picture when that changes its size, before it is drawn again
    if (at)
      el.style.cssText = `left:${((100 * at[0]) / stage.clientWidth).toFixed(3)}%;top:${((100 * at[1]) / stage.clientHeight).toFixed(3)}%`;
  };
  const paint = () => {
    const eye = eyeNow();
    stage.hidden = !model;
    if (!shows || !model || !eye) {
      for (const el of [ahead, grip, beads.wrist, beads.tilt]) el.hidden = true;
      lines.style.display = 'none';
      return;
    }
    const { info, paintOf, chosen, small } = shows;
    const mine = model.parts.find((p) => p.servo !== undefined && p.servo === chosen);
    const sight = mine ? inSight(model, eye, wide, mine) : 1;
    hidden = sight < (hidden ? SEEN.enough : SEEN.little);
    const pointed =
      shows.points && over?.servo !== undefined ? model.parts.find((p) => p.servo === over?.servo) : undefined;
    const { why = '' } = led ?? {};
    picture.show({
      model, eye, colors: shows.colors, gone: drawn?.moved, through: hidden && !led, bare: small, barred: !!why,
      paintOf: (part) => (why && !part.servo && bars(info, why, part) ? 'mark' : paintOf(part)),
      outlined: [...new Set([mine, pointed].flatMap((p) => p ?? []))],
      ghost: led ? ghostOf(led.q) : turning?.what === 'wrist' && hand?.roll && drawn ? ghostOf({ ...armNow(drawn), [hand.roll]: turning.to }) : [],
    }); // prettier-ignore
    const front = model.floor && !small && seenAt(eye, wide, [FRONT, 0, 0]);
    place(ahead, front && Math.max(...front.map(Math.abs)) < 0.96 ? pixels([FRONT, 0, 0]) : undefined);
    const held = gripAt();
    if (held) side = held.way;
    const tip = held?.tip;
    place(grip, held?.at);
    grip.classList.toggle('off', !!shows.hand);
    grip.classList.toggle('on', !!led);
    grip.classList.toggle('barred', !!why);
    grip.setAttribute('aria-label', shows.hand ? `Hand handle: ${shows.hand}` : 'Hand handle');
    grip.classList.toggle('faint', !!turning);
    const path = (points: (readonly [number, number] | undefined)[]) =>
      points.flatMap((p, i) => (p ? [`${i ? 'L' : 'M'}${p[0].toFixed(1)} ${p[1].toFixed(1)}`] : [])).join('');
    // the ring and the arc with their beads. A bead that is held stands where it was put; the robot's part follows it
    const both = tracks();
    for (const what of ['wrist', 'tilt'] as const) {
      const { track = [], is = 0 } = both?.[what] ?? {};
      const [line, bead] = [what === 'wrist' ? round : bow, beads[what]];
      const at = track.length > 1 && held?.at ? onTrack(track, turning?.what === what ? turning.to : is) : undefined;
      line?.setAttribute('d', at ? path(track.map(([, p]) => p)) : '');
      place(bead, at);
      bead.classList.toggle('off', !!shows.hand);
      bead.classList.toggle('on', turning?.what === what);
      bead.classList.toggle('faint', !!led || (!!turning && turning.what !== what));
    }
    lines.style.display = held?.at ? '' : 'none';
    stem?.setAttribute('d', held?.at && held.end ? path([held.end, held.at]) : '');
    if (!led || !tip) {
      for (const line of [drop, jaws, tether]) line?.setAttribute('d', '');
      lines.classList.remove('barred');
      return;
    }
    // how high the hand is, and where over the floor: the picture alone does not show how far away a thing is
    const ring = Array.from({ length: 25 }, (_, i) => pixels([tip[0] + 0.014 * Math.cos((i * Math.PI) / 12), tip[1] + 0.014 * Math.sin((i * Math.PI) / 12), 0])); // prettier-ignore
    drop?.setAttribute('d', path([pixels(tip), pixels([tip[0], tip[1], 0])]) + path(ring));
    // and where its open jaws will come down, as in the camera's picture
    const { body } = led.around;
    const down = hand && shows.shape ? landing(hand, info, shows.shape, led.q, body) : [];
    jaws?.setAttribute(
      'd',
      down.map((line) => path(line.map((p) => pixels(outward((model as Model).body, p))))).join(''),
    );
    tether?.setAttribute('d', why ? path([pixels(tip), pixels(led.at)]) : '');
    lines.classList.toggle('barred', !!why);
  };

  const far = (q: Angles, aim: Required<Aim>): number => {
    if (!hand) return 0;
    const { tip } = chain(hand, q);
    return Math.hypot(tip.r - aim.r, tip.z - aim.z) + Math.abs(aim.turn - (q[hand.yaw] ?? 0)) * Math.max(0.05, Math.abs(tip.r));
  }; // prettier-ignore
  /** Goes on with the arm toward the finger, as far as one picture leaves time for. */
  const follow = (): boolean => {
    if (!led || !hand || !model) return false;
    const [began, aim] = [performance.now(), aimAt(hand, led.q, inward(model.body, led.at))];
    while (far(led.q, aim) > 0.002) {
      const next = lead(hand, title, led.q, aim, led.trim, led.around, 0.1);
      // on its way round something it may go away from the finger for a while: it is there when it goes no farther
      if (Object.keys(next.q).every((n) => Math.abs((next.q[n] ?? 0) - (led?.q[n] ?? 0)) < 1e-4)) {
        led.why = next.why || 'Arm at full reach';
        return false;
      }
      led.way.push((led.q = next.q));
      if (performance.now() - began > TIRED) return true;
    }
    led.why = '';
    return false;
  };
  const aimOf = (q: Angles): Required<Aim> => {
    const { tip } = chain(hand as Hand, q);
    return { turn: q[(hand as Hand).yaw] ?? 0, r: tip.r, z: tip.z };
  };
  /** Says what comes next on the way, when that is something else than before. */
  const tellLed = (isFirst = false) => {
    if (!led || !hand || !shows?.state) return;
    const is = aimOf(armNow(shows.state));
    const passed = led.way.findLastIndex((q) => far(q, is) < AHEAD);
    if (passed > 0) led.way.splice(0, passed);
    const to = aimOf(led.way[0] ?? led.q);
    const text = JSON.stringify([to, led.why]);
    if (text === led.to && !isFirst) return;
    led.to = text;
    const { by } = led;
    if (tells.lead?.({ ...to, joints: led.q, why: led.why }, by, isFirst) === false) end(by);
  };
  /** set while the hand is led, and for one picture after it: the handle is kept inside the picture, except in a small panel */
  let keeps = false;
  const again = () => {
    frame ||= requestAnimationFrame(() => {
      frame = 0;
      const plays = performance.now() < until;
      if (plays && play.last) pose(play.at(clock.go(performance.now() / 1000, play.last.now + LAG)));
      const more = follow() || plays;
      tellLed();
      const glides = goesBack();
      const eye = eyeNow();
      if (shows?.small) {
        if (!led && (!plays || glides)) fit();
      } else if (keeps && eye && !turns.size) {
        const kept = keepHand(eye);
        if (kept !== eye) {
          if (own) own = kept;
          else first = kept;
          tells.drawn?.(model, kept);
        }
        keeps = !!led;
      }
      paint();
      if (more || glide) again();
    });
  };
  /** A small picture on its way back to its first side, one picture farther. */
  const goesBack = () => {
    if (!glide) return false;
    const part = matchMedia('(prefers-reduced-motion: reduce)').matches ? 1 : Math.min(1, (performance.now() - glide.began) / BACK.takes); // prettier-ignore
    const left = (1 + Math.cos(Math.PI * part)) / 2;
    const { around, above } = glide.from;
    aside = part < 1 ? { around: FIRST.around + around * left, above: FIRST.above + above * left } : undefined;
    if (!aside) glide = undefined;
    return true;
  };
  const goBack = () => {
    if (!aside || led || turns.size) return;
    const around = aside.around - FIRST.around;
    glide = { from: { around: Math.atan2(Math.sin(around), Math.cos(around)), above: aside.above - FIRST.above }, began: performance.now() }; // prettier-ignore
    again();
  };
  /** Somebody holds the small picture: it stays as it is. */
  const holds = () => {
    clearTimeout(back);
    glide = undefined;
  };
  const rests = () => {
    clearTimeout(back);
    if (aside && !led && !turns.size) back = setTimeout(goBack, BACK.after);
  };
  const look = (change: (eye: Eye, first: Eye) => Eye) => {
    if (!first) return;
    own = change(own ?? first, first);
    tells.drawn?.(model, own);
    again();
  };
  const fit = () => {
    if (!model || !wide) return;
    first = firstEye(model, wide, aside);
    if (shows?.small) first = { ...first, far: first.far * 0.9 };
    fitted = first;
    first = keepHand(first);
  };

  /** Takes this as what is drawn. */
  const pose = (state: State | undefined) => {
    model = shows?.shape && state ? modelOf(shows.info, shows.shape, state) : undefined;
    drawn = state;
    // the first view fits the robot as it was then, and does not follow a robot that stands up, unless it grows out of it
    const out = !own && first && model && !led && model.parts.some((p) => Math.max(...(seenAt(first as Eye, wide, p.at) ?? [9]).map(Math.abs)) > 1); // prettier-ignore
    if (!first || out) fit();
    // the arm was moved by something else than the handle: in the first view the handle stays in sight, no farther away than
    // that needs
    else if (!own && !led) first = keepHand(fitted ?? first);
    tells.drawn?.(model, eyeNow());
  };

  // ---------------------------------------------------------------- turning, enlarging, pointing

  const point = (part: Part | undefined) => {
    if (part === over) return;
    const other = part?.servo !== over?.servo || part?.link !== over?.link;
    over = part;
    stage.classList.toggle('over', !!part);
    if (!other) return;
    stage.title = tells.point?.(part) ?? '';
    if (!stage.title) stage.removeAttribute('title');
    if (shows?.points) again();
  };
  stage.addEventListener('pointerdown', (e) => {
    if (e.button || turns.size > 1 || (shows?.small && (led || turns.size))) return;
    holds();
    stage.setPointerCapture(e.pointerId);
    turns.set(e.pointerId, { x: e.clientX, y: e.clientY, far: turns.size > 0 });
    if (turns.size > 1) for (const t of turns.values()) t.far = true;
  });
  stage.addEventListener('pointermove', (e) => {
    const from = turns.get(e.pointerId);
    if (!from) {
      if (!shows?.small && !turns.size && e.pointerType === 'mouse') point(under(e));
      return;
    }
    const [dx, dy] = [e.clientX - from.x, e.clientY - from.y];
    if (!from.far && Math.hypot(dx, dy) < 5) return; // a click with a hand that trembles
    const other = [...turns].find(([id]) => id !== e.pointerId)?.[1];
    turns.set(e.pointerId, { x: e.clientX, y: e.clientY, far: true });
    stage.classList.add('dragged');
    stage.removeAttribute('title');
    if (other) {
      const apart = (x: number, y: number) => Math.max(20, Math.hypot(x - other.x, y - other.y));
      look((eye, first) => nearer(eye, apart(e.clientX, e.clientY) / apart(from.x, from.y), first));
    } else if (!shows?.small) look((eye) => turned(eye, -dx / 120, dy / 120));
    else if (!led && first) {
      const { around, above } = turned(first, -dx / 120, dy / 120);
      aside = { around, above };
      fit();
      again();
    }
  });
  const up = (e: PointerEvent, click: boolean) => {
    const from = turns.get(e.pointerId);
    if (!from) return;
    turns.delete(e.pointerId);
    if (!turns.size) stage.classList.remove('dragged');
    if (click && !from.far) tells.press?.(under(e));
    if (!shows?.small) return;
    const now = click && !from.far ? performance.now() : -Infinity;
    if (now - pressed < BACK.twice) goBack();
    else rests();
    pressed = now;
  };
  stage.addEventListener('pointerup', (e) => up(e, true));
  stage.addEventListener('pointercancel', (e) => up(e, false));
  stage.addEventListener('pointerleave', () => point(undefined));
  stage.addEventListener('wheel', (e) => {
    if (shows?.small || e.ctrlKey) return; // the browser's own zoom
    e.preventDefault();
    look((eye, first) => nearer(eye, Math.exp(-Math.max(-100, Math.min(100, e.deltaY)) / 500), first));
  }, { passive: false }); // prettier-ignore

  // ---------------------------------------------------------------- leading the hand

  grip.addEventListener('pointerdown', (e) => {
    if (e.button || led) return;
    e.preventDefault();
    const eye = eyeNow();
    if (shows?.hand) tells.refused?.(shows.hand);
    if (shows?.hand !== '' || !hand || !model || !eye || !shows.state || !shows.shape) return;
    const q = armNow(shows.state);
    const around = standing(shows.shape, shows.info, q);
    const tip = outward(model.body, tipOf(hand, q));
    const at = dragged(eye, wide, spotOf(e), tip);
    if (!around || !at) {
      tells.refused?.('Let the robot stand still first');
      return;
    }
    grip.setPointerCapture(e.pointerId);
    holds();
    led = { by: e, off: tip.map((v, k) => v - (at[k] ?? 0)) as Vec, at: tip, trim: tells.pointing(q), q, way: [q], to: '', why: '', around }; // prettier-ignore
    keeps = true;
    point(undefined);
    tellLed(true);
    again();
  });
  grip.addEventListener('pointermove', (e) => {
    const eye = eyeNow();
    if (led?.by.pointerId !== e.pointerId || !eye || !model || !hand) return;
    // always from where the finger took it: the plane goes through that height, or through that place
    const at = dragged(eye, wide, spotOf(e), led.at.map((v, k) => v - (led?.off[k] ?? 0)) as Vec);
    if (!at) return;
    led.by = e;
    led.at = at.map((v, k) => v + (led?.off[k] ?? 0)) as Vec;
    again();
  });
  function end(e: PointerEvent) {
    if (led?.by.pointerId !== e.pointerId) return;
    led = undefined;
    tells.let?.(e);
    rests();
    again();
  }
  for (const kind of ['pointerup', 'pointercancel', 'lostpointercapture'] as const) grip.addEventListener(kind, end);

  // ---------------------------------------------------------------- turning the wrist, tilting the hand

  /** The angle whose place on its track is nearest to the finger, no farther round than a finger goes in one move. */
  const turnTo = (e: PointerEvent, first: boolean) => {
    const { track = [], is = 0 } = (turning && tracks()?.[turning.what]) ?? {};
    if (!turning || !track.length) return;
    const r = stage.getBoundingClientRect();
    // a finger that only lands on a bead asks for nothing: it leads the bead from where it took it
    const bead = onTrack(track, is);
    if (first && bead) turning.off = [e.clientX - r.left - bead[0], e.clientY - r.top - bead[1]];
    const was = Number.isNaN(turning.to) ? is : turning.to;
    const finger = [e.clientX - r.left - turning.off[0], e.clientY - r.top - turning.off[1]] as const;
    let best: [number, number] | undefined;
    for (const [angle, at] of track) {
      if (Math.abs(angle - was) > 75 * DEG) continue;
      const far = Math.hypot(at[0] - finger[0], at[1] - finger[1]);
      if (!best || far < best[1]) best = [angle, far];
    }
    if (!best) return;
    turning = { ...turning, by: e, to: best[0] };
    if (tells.turn?.({ what: turning.what, to: best[0] }, e, first) === false) endTurn(e);
    again();
  };
  function endTurn(e: PointerEvent) {
    if (turning?.by.pointerId !== e.pointerId) return;
    turning = undefined;
    tells.let?.(e);
    again();
  }
  for (const what of ['wrist', 'tilt'] as const) {
    const bead = beads[what];
    bead.addEventListener('pointerdown', (e) => {
      if (e.button || led || turning) return;
      e.preventDefault();
      if (shows?.hand) tells.refused?.(shows.hand);
      if (shows?.hand !== '') return;
      bead.setPointerCapture(e.pointerId);
      turning = { by: e, what, to: NaN, off: [0, 0] };
      point(undefined);
      turnTo(e, true);
    });
    bead.addEventListener('pointermove', (e) => {
      if (turning?.by.pointerId === e.pointerId) turnTo(e, false);
    });
    for (const kind of ['pointerup', 'pointercancel', 'lostpointercapture'] as const)
      bead.addEventListener(kind, endTurn);
  }

  const watch = new ResizeObserver(() => {
    if (!host.clientHeight || !host.clientWidth) return; // hidden
    wide = host.clientWidth / host.clientHeight;
    if (!(led && shows?.small)) fit();
    tells.drawn?.(model, eyeNow());
    again();
  });
  watch.observe(host);

  return {
    /** What has changed. It is drawn once, in the browser's next picture, and nothing is drawn while nothing changes. */
    show: (change: Partial<Shows>) => {
      const was = shows;
      shows = { ...(shows as Shows), ...change };
      const { info, shape, state } = shows;
      if (shape !== was?.shape || info !== was?.info) hand = handOf(info, shape);
      const same = shape === was?.shape && info === was?.info;
      let moved = false;
      if (!same || state !== was.state) {
        if (!same || !state) play.forget();
        const here = performance.now();
        if (here > until) clock.reset();
        if (state) {
          play.add(state);
          clock.hear(state.now, here / 1000);
        }
        // What is drawn stays until something looks different: servos and tilt sensor flutter a little all the time.
        // Then the movement is played, so the joints run on and do not jump ten times a second.
        const end = state && play.at(state.now + READ);
        const now = shape && end ? modelOf(info, shape, end) : undefined;
        moved = looksOther(model, now);
        if (moved && same && model && now) until = here + 1000 * REST;
        else if (moved) {
          until = 0;
          pose(end);
        }
      }
      if (led && (shows.hand !== '' || !state)) end(led.by);
      if (turning && (shows.hand !== '' || !state)) endTurn(turning.by);
      if (!first) fit();
      const looks = (['colors', 'paintOf', 'chosen', 'hand', 'small', 'points'] as const).every((k) => was?.[k] === shows?.[k]); // prettier-ignore
      if (moved || !looks) again();
    },
    /** Radians to the side and up; the eye stops straight above and at the height of the floor. */
    turn: (around: number, above: number) => look((eye) => turned(eye, around, above)),
    zoom: (times: number) => look((eye, first) => nearer(eye, times, first)),
    /** From this side, wherever the eye was: radians round the robot, 0 is straight ahead of it, and above the floor. */
    from: (around: number, above: number) => look((eye) => turned({ ...eye, around, above: 0 }, 0, above)),
    /** Back to the first view: fitted to the robot as it is now, and in a small panel the very one it had. */
    reset: () => {
      own = undefined;
      if (!shows?.small) fit();
      tells.drawn?.(model, first);
      again();
    },
    end: () => {
      cancelAnimationFrame(frame);
      clearTimeout(back);
      watch.disconnect();
      picture.end();
      for (const el of [stage, ahead, lines, grip, beads.wrist, beads.tilt]) el.remove();
    },
  };
}
