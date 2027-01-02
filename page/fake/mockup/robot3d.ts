// The robot of the mockups: robot3d.ts as the website has it, on a robot that is only a program. Between them are the
// website's own controls and its own connection, so the arm here goes as fast, as far and as softly as on the website.
import { aimAt, type Angles, chain, DEG, type Hand, handOf, landing, tipOf } from '../../src/robot/hand.ts';
import { HEAT, heatOf } from '../../src/robot/heat.ts';
import type { Part } from '../../src/robot/model.ts';
import { poseNow } from '../../src/robot/moves.ts';
import { inward, type Vec } from '../../src/robot/shape.ts';
import { Controls, goPose, pointerOf, type Speed, type StickName } from '../../src/ui/controls.ts';
import style from '../../src/ui/robot3d.css?inline';
import { robot3d, type Shows } from '../../src/ui/robot3d.ts';
import { floorAt as floorSeen, JAWS, seenAt as seenIn, Take } from '../../src/ui/take.ts';
import type { Color, Colors } from '../../src/ui/scene.ts';
import { Block } from '../block.ts';
import { Line } from '../line.ts';
import { draw, HEIGHT, LENS, WIDTH } from '../room.ts';
import { type Laid, lay } from './things.ts';

export { HEAT, heatOf };
/** The CSS color of a temperature by the limit of its own part. */
export const colorOf = (heat: number, limit: number) => `rgb(${heatOf(heat, limit).join(' ')})`;

type Pose = 'standing' | 'lying';
export interface Options {
  pose?: Pose;
  /** how the arm is at first: carry, look_down, look_ahead, reach_forward, straight_up, reach_down */
  arm?: string;
  small?: boolean;
  /** '' the hand can be dragged, a sentence why not, undefined no handle */
  hand?: string;
  /** under a finger, up and down scrolls the screen */
  scrolls?: boolean;
  chosen?: string;
  temps?: Record<string, number | null>;
  /** blocks on the floor to take, each with its meters ahead and to the left */
  blocks?: [ahead: number, left: number][];
  /** what lies on the floor */
  things?: Laid[];
  /** milliseconds between two reports; left out: 100, as of the real robot */
  every?: number;
}
type Ways = Partial<Record<string, number>>;
export interface Events {
  /** under the mouse: the joint, or undefined */
  point: (joint: string | undefined) => void;
  /** pressed: the joint, or undefined beside every servo */
  choose: (joint: string | undefined) => void;
  /** why the arm, or the body, goes no farther, or why nothing can move; empty when that is over */
  limit: (why: string) => void;
  /** the hand is led: where to, in meters and radians in the axes of the body; undefined when it is let go */
  hand: (to: { turn: number; r: number; z: number; joints: Angles } | undefined) => void;
  /** every tenth of a second: the angles as measured */
  state: (angles: Angles) => void;
}

const LIGHT: Record<keyof Colors, string> = {
  metal: '#c6cfd4', servo: '#2a343b', bright: '#eef1f2', dark: '#59656e', lit: '#1d4d60', line: '#46545e', grid: '#46545e', floor: '#fbfcfc',
  ground: '#e6eaec', blank: '#ffffff', mark: '#ffbf00', ghost: '#16212a', ring: '#ffffff', halo: '#16212a',
}; // prettier-ignore
const DARK: Record<keyof Colors, string> = {
  metal: '#5d6c77', servo: '#7d95a3', bright: '#8c9aa4', dark: '#43525d', lit: '#8cc9dc', line: '#0f161b', grid: '#7d8f9a', floor: '#1b252c',
  ground: '#12191e', blank: '#ffffff', mark: '#ffbf00', ghost: '#e8eef1', ring: '#ffffff', halo: '#000000',
}; // prettier-ignore
/** Every color can be set by the page: --robot-ground, --robot-metal and so on, on the element or above it. */
function colorsOf(el: HTMLElement): Colors {
  const css = getComputedStyle(el);
  const probe = el.appendChild(document.createElement('i'));
  const table = matchMedia('(prefers-color-scheme: dark)').matches ? DARK : LIGHT;
  const all = Object.entries(table).map(([name, otherwise]) => {
    probe.style.color = css.getPropertyValue(`--robot-${name}`) || otherwise;
    const [r = 0, g = 0, b = 0] = (getComputedStyle(probe).color.match(/[\d.]+/g) ?? []).map(Number);
    return [name, [r / 255, g / 255, b / 255]];
  });
  probe.remove();
  return Object.fromEntries(all) as Colors;
}

/** Puts a robot into `host`. Only one on a screen: a browser has few pictures of this kind. */
export function robot(host: HTMLElement, options: Options = {}) {
  if (!document.getElementById('robot3d-style')) {
    const sheet = document.createElement('style');
    sheet.id = 'robot3d-style';
    sheet.textContent = style;
    document.head.append(sheet);
  }
  if (getComputedStyle(host).position === 'static') host.style.position = 'relative';
  host.classList.toggle('scrolls', options.scrolls);

  const line = new Line(new URL('robot:/files/'));
  const fake = line.robot;
  const { info, looks: shape } = fake;
  const controls = new Controls({ live: line.live, info, shape });
  const end = controls.start();
  const take = new Take(controls, info);
  const arm = handOf(info, shape) as Hand;
  const byTitle = new Map(info.joints.flatMap((j) => [[j.name, j.name], [j.title, j.title && j.name], [String(j.servo), j.name]])); // prettier-ignore
  const named = (name: string) => byTitle.get(name) ?? name;
  const handlers: { [K in keyof Events]?: Events[K] } = {};
  const temps = new Map<string, number | null>(info.joints.map((j, i) => [j.name, 36 + ((i * 7) % 11)]));
  let pose: Pose = options.pose ?? 'standing';
  if (pose === 'standing') fake.standNow();
  fake.poseNow(options.arm ?? (pose === 'standing' ? 'look_ahead' : 'carry'));

  fake.blocks = (options.blocks ?? []).map(([ahead, left]) => new Block(-left, ahead));
  const loose = lay(fake, options.things ?? []);

  const limitOf = (joint: string) => info.joints.find((j) => j.name === joint)?.temperature?.[1] ?? 80;
  const paint = (): Shows['paintOf'] => (part: Part) => {
    if (part.servo === undefined) return part.look ?? 'metal';
    const heat = temps.get(part.servo);
    return typeof heat === 'number' ? (heatOf(heat, limitOf(part.servo)).map((v) => v / 255) as unknown as Color) : 'none';
  }; // prettier-ignore
  /** what bars the hand that is led; undefined while nobody leads it */
  let leading: string | undefined;
  /** what the last picture of the camera was made from, and the path in it */
  let pictured = ['', ''];
  /** where the jaws come down in that picture: the middle between them, how the line from jaw to jaw stands, how far apart */
  let marked: { at: [number, number]; turn: number; apart: number } | undefined;
  /** the place on the floor that a finger pulls at, in the axes of the body */
  let pulled: Vec | undefined;
  const measured = (): Angles => Object.fromEntries(info.joints.map((j, i) => [j.name, fake.measured[i] ?? 0]));
  const eye = () => fake.seat(info.sensors.find((s) => s.kinds.includes('color'))?.frame ?? '');
  const seenAt = ([x = 0, y = 0, z = 1]: number[]): [number, number] => [
    (LENS.fx * x) / z + LENS.cx,
    (LENS.fy * y) / z + LENS.cy,
  ];
  /** The jaws' landing place in the camera's picture with the wrist turned so: its middle, its turn in radians, its width. */
  const markOf = (q: Angles, high = 0) => {
    const [seat, body] = [eye(), controls.standsNow()];
    const lines = seat && body ? landing(arm, info, shape, q, { ...body, height: body.height - high }).map((line) => line.map((p) => inward(seat, p))) : [];
    const [a, b] = lines.map((line) => line.map(seenAt));
    if (!a?.[0] || !a[1] || !b?.[0] || !b[1] || lines.flat().some(([, , far]) => far < 0.02)) return undefined;
    const [m, n] = [a, b].map(([p, r]) => [((p?.[0] ?? 0) + (r?.[0] ?? 0)) / 2, ((p?.[1] ?? 0) + (r?.[1] ?? 0)) / 2]) as [number[], number[]]; // prettier-ignore
    const [dx, dy] = [(m[0] ?? 0) - (n[0] ?? 0), (m[1] ?? 0) - (n[1] ?? 0)];
    return { at: [((m[0] ?? 0) + (n[0] ?? 0)) / 2, ((m[1] ?? 0) + (n[1] ?? 0)) / 2] as [number, number], turn: Math.atan2(dy, dx), apart: Math.hypot(dx, dy) };
  }; // prettier-ignore
  /** The place on the floor that this point of the camera's picture shows, in the axes of the body; nothing beyond 0.8 m. */
  const floorAt = (u: number, v: number): Vec | undefined => {
    const [seat, body] = [eye(), controls.standsNow()];
    if (!seat || !body) return undefined;
    const over = (p: Vec) => p[2] + body.height - p[0] * Math.sin(body.pitch) + p[1] * Math.sin(body.roll);
    return floorSeen(seat, over, LENS, u, v);
  };
  const view = robot3d(host, {
    point: (part) => {
      handlers.point?.(part?.servo);
      return info.joints.find((j) => j.name === part?.servo)?.title;
    },
    press: (part) => handlers.choose?.(part?.servo),
    pointing: controls.pointing,
    lead: ({ turn, r, z, joints, why }, by, first) => {
      leading = why;
      if (!controls.dragTo({ what: 'hand', turn, r, z }, first ? pointerOf(by) : '')) return false;
      handlers.hand?.({ turn, r, z, joints });
      return true;
    },
    turn: (to, by, first) => controls.dragTo(to, first ? pointerOf(by) : ''),
    let: (by) => {
      leading = undefined;
      controls.lift(pointerOf(by));
      handlers.hand?.(undefined);
    },
    refused: (why) => handlers.limit?.(why),
    lost: () => (host.textContent = "This browser can't show the robot."),
  });
  const shows = () => ({
    info,
    shape,
    state: line.live.view.state ?? fake.state(),
    colors: colorsOf(host),
    paintOf: paint(),
  });
  const settings = ({ small, hand, chosen }: Options) => ({
    ...(small !== undefined && { small }), ...(chosen !== undefined && { chosen: named(chosen) }), hand, points: true,
  }); // prettier-ignore
  const heat = (all: Record<string, number | null>) => {
    for (const [name, value] of Object.entries(all)) temps.set(named(name), value);
  };
  heat(options.temps ?? {});
  let hand = options.hand;
  view.show({ ...shows(), ...settings({ ...options, hand }) });
  const dark = matchMedia('(prefers-color-scheme: dark)');
  const recolor = () => view.show({ colors: colorsOf(host) });
  dark.addEventListener('change', recolor);

  /** what shall move, and was asked for before the robot could */
  let asked: Ways | undefined;
  let begun = false;
  const ready = () => line.live.view.inControl && line.live.view.state?.status === 'ready';
  /** Like a robot of the website that somebody has taken control of. */
  let taking = false;
  let said = '';
  const watch = setInterval(() => {
    const { state, inControl, link, note } = line.live.view;
    if (!state) return;
    controls.see(true, true);
    if (link === 'on' && !inControl && !taking && pose === 'standing') {
      taking = true;
      void line.live.take().then(() => (taking = false));
    }
    if (!begun && ready()) {
      begun = true;
      if (asked) hold(asked);
    }
    const why = leading ?? (controls.get().limit || (note && note.id !== heard ? note.text : ''));
    if (note) heard = note.id;
    if (why !== said) handlers.limit?.(why);
    said = why;
    handlers.state?.(Object.fromEntries(info.joints.map((j, i) => [j.name, state.measured[i] ?? 0])));
  }, 100);
  const takes = setInterval(() => take.tick(), 50);
  let heard = -1;
  let told = -Infinity;
  let fast = requestAnimationFrame(function next() {
    const now = performance.now();
    if (now - told >= (options.every ?? 100)) {
      told = now;
      view.show({ state: fake.state() });
    }
    fast = requestAnimationFrame(next);
  });

  /** Holds the controls of the website that go with these numbers, and lets go of the others. */
  const WAYS: Record<string, [string, string]> = {
    out: ['arm-out', 'arm-in'], up: ['arm-up', 'arm-down'], turn: ['arm-left', 'arm-right'], tilt: ['arm-tilt-up', 'arm-tilt-down'],
    wrist: ['arm-roll-left', 'arm-roll-right'], forward: ['walk-forward', 'walk-back'], left: ['walk-left', 'walk-right'],
    spin: ['walk-turn-left', 'walk-turn-right'], height: ['body-up', 'body-down'],
    roll: ['body-right', 'body-left'], pitch: ['body-forward', 'body-back'],
  }; // prettier-ignore
  const hold = (ways: Ways) => {
    for (const [name, [more, less]] of Object.entries(WAYS)) {
      const way = ways[name] ?? 0;
      for (const [id, on] of [[more, way > 0.3], [less, way < -0.3]] as const) {
        const held = controls.get().on.includes(id);
        if (on && !held) controls.press(id, 'mockup');
        if (!on && held) controls.letGo(id, 'mockup', false);
      }
    }
  }; // prettier-ignore
  return {
    /** all 24, in the order of the robot's own list */
    servos: info.joints.map((j) => ({
      joint: j.name, title: j.title, number: j.servo, limits: j.limits, temperature: j.temperature,
      leg: info.legs.find((l) => l.joints.includes(j.name))?.title,
    })), // prettier-ignore
    on: <K extends keyof Events>(what: K, handler: Events[K]) => void (handlers[what] = handler),
    /** a joint is named by its name, its title or its number */
    set: (next: Options) => {
      if ('hand' in next) ({ hand } = next);
      if (next.temps) heat(next.temps);
      view.show({ ...settings({ ...next, hand }), ...(next.temps && { paintOf: paint() }) });
      if (next.pose && next.pose !== pose) {
        ({ pose } = next);
        void (pose === 'standing' ? line.live.stand() : line.live.lieDown());
      }
      if (next.arm !== undefined) controls.go(goPose(next.arm));
    },
    /** as its keys do, -1, 0 or 1 for each: out, up, turn (left is 1), tilt, wrist, and forward, left, spin, height. What is not named rests. */
    move: (ways: Ways) => {
      if (begun) hold(ways);
      else asked = ways;
    },
    /** a joystick of the website: how far it is pushed to the right and up, each -1 to 1; 0 and 0 lets go of it */
    push: (stick: StickName, right: number, up: number) => {
      const from = `mockup ${stick}`;
      const held = controls.get().thumbs.includes(stick);
      if (!right && !up) {
        if (held) controls.lift(from);
      } else if (begun && (held || controls.hold(stick, from))) controls.push(stick, from, right, up);
    },
    /** how fast it goes: it counts as on the website, a higher one from the next push */
    speed: (speed: Speed, shift: boolean) => {
      controls.choose({ speed });
      controls.setShift(shift);
    },
    level: () => controls.go('body-level'),
    /** these joints are there at once */
    put: (joints: Angles) => fake.put(joints),
    /** what the arm is at: degrees, millimeters, the gripper in percent, the position it is in and the one it goes to */
    now: () => {
      const q = controls.armNow() ?? {};
      const { tip, f } = chain(arm, q);
      const grip = info.joints.find((j) => j.opening);
      const [closed, open] = grip?.opening ?? [0, 1];
      const jaws = fake.seat('gripper_tip');
      const { x, y, heading } = fake.stand;
      // how far each block lies from the point between the jaws: ahead and to the left, as the robot looks, in millimeters
      const blocks = fake.blocks.map(({ place }) => {
        const [right, ahead] = [place.at[0] - x, place.at[1] - y];
        const [c, s] = [Math.cos(heading), Math.sin(heading)];
        return [
          1000 * (c * ahead - s * right - (jaws?.at[0] ?? 0)),
          1000 * (-s * ahead - c * right - (jaws?.at[1] ?? 0)),
        ];
      });
      return {
        out: tip.r * 1000, up: tip.z * 1000, points: f / DEG, swing: (q[arm.yaw] ?? 0) / DEG, wrist: (q[arm.roll ?? ''] ?? 0) / DEG,
        grip: (100 * ((q[grip?.name ?? ''] ?? 0) - closed)) / (open - closed), holds: fake.gripped, blocks,
        pose: poseNow(info, line.live.view.state) ?? '', going: controls.get().pose, on: controls.get().on, moves: fake.status === 'moving',
        things: loose.map((t) => ({ taken: t.taken, at: t.place.at })), stand: { ...fake.stand },
      };
    }, // prettier-ignore
    /** Draws what the camera sees from where it truly is. Gives where the jaws come down, as the path of a drawing. */
    look: (canvas: HTMLCanvasElement, fine = 1) => {
      // at rest nothing new is to be seen; a servo trembles by less than this
      const held = fake.measured.map((v, i) => Math.abs((v ?? 0) - (fake.commanded[i] ?? 9)) < 0.005);
      const now = JSON.stringify([
        fine,
        fake.commanded,
        held,
        fake.stand.x,
        fake.stand.y,
        fake.stand.heading,
        fake.blocks,
      ]);
      if (now === pictured[0]) return pictured[1];
      const seat = fake.seat(info.sensors.find((s) => s.kinds.includes('color'))?.frame ?? '');
      if (!seat) return '';
      [canvas.width, canvas.height] = [WIDTH * fine, HEIGHT * fine];
      const rgba = draw(fake.stand, seat, fake.round, fake.things(), fine);
      canvas.getContext('2d')?.putImageData(new ImageData(rgba, canvas.width, canvas.height), 0, 0);
      const q = measured();
      const body = controls.standsNow();
      const seen = body ? landing(arm, info, shape, q, body).map((line) => line.map((p) => inward(seat, p))) : [];
      marked = markOf(q);
      const at = ([x, y, z]: number[]) => `${(LENS.fx * (x ?? 0)) / (z ?? 1) + LENS.cx} ${(LENS.fy * (y ?? 0)) / (z ?? 1) + LENS.cy}`; // prettier-ignore
      const near = seen.flat().some(([, , far]) => far < 0.02);
      pictured = [now, near ? '' : seen.map((line) => `M${line.map(at).join('L')}`).join('')];
      return pictured[1];
    },
    /** Where the jaws come down in the picture of `look`, for a view box of 256 by 160: middle, turn in degrees, width. */
    mark: () => marked && { at: marked.at, turn: marked.turn / DEG, apart: marked.apart },
    /**
     * The bead of the ring round that mark: the line from jaw to jaw shall stand at this angle in the picture, in degrees.
     * Nothing moves by that: the wrist goes there with the next hold.
     */
    ring: (angle: number) => {
      const q = take.over();
      const roll = q?.[arm.roll ?? ''] ?? 0;
      const [is, then] = q ? [markOf(q), markOf({ ...q, [arm.roll ?? '']: roll + 0.2 })] : [];
      if (!is || !then || !arm.roll) return false;
      const near = (a: number, turn: number) => a - turn * Math.round(a / turn);
      const way = Math.sign(near(then.turn - is.turn, 2 * Math.PI)) || 1;
      // the jaws are alike: the shorter way round
      take.turnTo(roll + way * near(angle * DEG - is.turn, Math.PI));
      return true;
    },
    /**
     * A finger pulls at the floor in the picture of `look`: what it touched first stays under it, so the hand goes the
     * other way, at its height. `u`, `v`: where the finger is, in the view box of 256 by 160.
     */
    pull: (by: PointerEvent, u: number, v: number, first: boolean) => {
      const at = floorAt(u, v);
      if (first) pulled = at;
      if (!pulled || !at) return false;
      const q = measured();
      const tip = tipOf(arm, q);
      const to = aimAt(arm, q, [tip[0] + pulled[0] - at[0], tip[1] + pulled[1] - at[1], chain(arm, q).tip.z]);
      return controls.dragTo({ what: 'hand', ...to }, first ? pointerOf(by) : '');
    },
    /** Taking from the floor: a mark on the floor, and one button that is held. */
    take: {
      /** The arm goes to where the hand looks at the floor from above; the same again cancels. */
      look: () => take.look(),
      hold: () => take.hold(),
      release: () => take.release(),
      /** Puts the mark where this point of the camera's picture (256 by 160) shows the floor; false where it shows none. */
      mark: (u: number, v: number) => take.press(eye(), LENS, u, v),
      leave: () => take.leave(),
      /**
       * What the page draws into the camera's picture, in its 256 by 160: the mark, the two lines where the jaws come
       * down with their turn in degrees, the edge of the floor that the hand can take from, and what the button does.
       */
      seen: () => {
        const [seat, body, shown] = [eye(), controls.standsNow(), take.get()];
        const inPicture = (p: Vec) => (seat ? seenIn(seat, LENS, p) : undefined);
        // the mark is where the finger was, the bars at the height at which the jaws take hold
        const high = take.rise();
        const level = body && { ...body, height: body.height - JAWS };
        const over = take.over();
        const edge = take.zone().map(([x, y, z]) => inPicture([x, y, z + high]));
        const lines =
          seat && level && over ? landing(arm, info, shape, over, level).map((l) => l.map((p) => inPicture(p))) : [];
        const jaws = over && markOf(over, JAWS);
        return {
          ...shown,
          at: shown.at && inPicture([shown.at[0], shown.at[1], shown.at[2] + high]),
          jaws:
            jaws && lines.flat().every(Boolean)
              ? { turn: jaws.turn / DEG, apart: jaws.apart, lines: lines as [number, number][][] }
              : undefined,
          zone:
            edge.every(Boolean) && edge.length > 2
              ? `M${edge.map((p) => p?.map((v) => v.toFixed(1)).join(' ')).join('L')}Z`
              : '',
        };
      },
    },
    /** The finger of `ring` or `pull` is up. */
    drop: (by: PointerEvent) => controls.lift(pointerOf(by)),
    /** The jaws go to this opening, 0 to 100, and stop there. */
    grip: (percent: number) => controls.gripTo(percent / 100),
    /** the mockup has control of its robot, which takes a moment after the start */
    ready,
    gripper: (opens: boolean) => controls.go(opens ? 'grip-open' : 'grip-close'),
    /** everything that moves stops at once */
    halt: () => {
      asked = undefined;
      take.cancel();
      controls.letGoAll();
    },
    view: (what: 'first' | 'above' | 'side' | 'left' | 'right' | 'in' | 'out') => {
      const turn = Math.PI / 6;
      if (what === 'first') view.reset();
      else if (what === 'in' || what === 'out') view.zoom(what === 'in' ? 1.25 : 0.8);
      else if (what === 'left' || what === 'right') view.turn(what === 'left' ? turn : -turn, 0);
      // from above with the front upward; from the robot's right with the front to the right, as its drawings show it
      else if (what === 'above') view.from(Math.PI, Math.PI);
      else view.from(-Math.PI / 2, 0);
    },
    /** where the tip of the gripper is, by the angles measured: out and up in meters, turn in radians */
    hand: () => {
      const q = Object.fromEntries(info.joints.map((j, i) => [j.name, fake.measured[i] ?? 0]));
      const { tip, f } = chain(arm, q);
      return { turn: q[arm.yaw] ?? 0, out: tip.r, up: tip.z, points: f };
    },
    end: () => {
      clearInterval(watch);
      clearInterval(takes);
      cancelAnimationFrame(fast);
      dark.removeEventListener('change', recolor);
      end();
      line.end();
      view.end();
    },
  };
}
