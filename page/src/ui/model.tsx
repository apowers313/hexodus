// The model on Home and on Servos: robot3d.ts, with what each of these screens shows of it.
import { useEffect, useMemo, useRef, useState } from 'react';
import { belongings, belongsTo, type Eye, type Model as Pose, notes, type Part } from '../robot/model.ts';
import { bodyUnknown, jointTitle, linkOf } from '../robot/words.ts';
import { useApp } from './app.ts';
import { Button } from './buttons.tsx';
import { pointerOf } from './controls.ts';
import { useControls } from './groups.tsx';
import { heatsOf } from './heat.tsx';
import type { ModelProps, ServosModelProps } from './model-box.tsx';
import { robot3d, type Tells } from './robot3d.ts';
import type { Color, Colors } from './scene.ts';
import { Sign } from './signs.tsx';

const COLORS: Record<keyof Colors, string | [light: string, dark: string]> = {
  metal: ['#c6cfd4', '#5d6c77'],
  servo: 'var(--servo)',
  bright: ['#eef1f2', '#8c9aa4'],
  dark: ['#59656e', '#43525d'],
  lit: 'var(--accent)',
  line: ['var(--metal-line)', '#0f161b'],
  grid: ['var(--metal-line)', '#7d8f9a'],
  floor: 'var(--panel)',
  ground: 'var(--ground)',
  blank: 'var(--panel)',
  mark: 'var(--amber)',
  ghost: 'var(--ink)',
  ring: 'var(--panel)',
  halo: 'var(--ink)',
};
/** The colors of the page as they are now, light or dark. `ground`: what lies behind the picture. */
function colorsOf(el: HTMLElement, ground: string): Colors {
  const dark = getComputedStyle(el).colorScheme === 'dark';
  const of = (color: string) => {
    el.style.color = color;
    const [r = 0, g = 0, b = 0] = (getComputedStyle(el).color.match(/[\d.]+/g) ?? []).map(Number);
    el.style.color = '';
    return [r / 255, g / 255, b / 255];
  };
  const all = Object.entries({ ...COLORS, ground }).map(([paint, color]) => [paint, of(typeof color === 'string' ? color : color[dark ? 1 : 0])]); // prettier-ignore
  return Object.fromEntries(all) as Colors;
}
const TURN = Math.PI / 6;
const CLOSER = 1.25;
const HALF = Math.PI; // more than there is: up or down to the end

/** The picture in an element of the page, and the page's colors for it. */
function usePicture(tells: Tells, ground = 'var(--ground)') {
  const host = useRef<HTMLDivElement>(null);
  const robot = useRef<ReturnType<typeof robot3d>>(undefined);
  const [colors, setColors] = useState<Colors>();
  const now = useRef(tells);
  useEffect(() => {
    now.current = tells;
  });
  useEffect(() => {
    const el = host.current;
    if (!el) return;
    let made: ReturnType<typeof robot3d> | undefined;
    try {
      made = robot3d(el, {
        point: (part) => now.current.point?.(part),
        press: (part) => now.current.press?.(part),
        lead: (to, by, first) => now.current.lead?.(to, by, first) ?? false,
        let: (by) => now.current.let?.(by),
        refused: (why) => now.current.refused?.(why),
        drawn: (model, eye) => now.current.drawn?.(model, eye),
        lost: () => now.current.lost(),
      });
    } catch (error) {
      console.warn(error);
      now.current.lost();
      return;
    }
    robot.current = made;
    const paint = () => setColors(colorsOf(el, ground));
    paint();
    // the computer may change to dark by itself in the evening
    const looks = ['(prefers-color-scheme: dark)', '(prefers-contrast: more)'].map((q) => matchMedia(q));
    for (const l of looks) l.addEventListener('change', paint);
    return () => {
      for (const l of looks) l.removeEventListener('change', paint);
      robot.current = undefined;
      made.end();
    };
  }, [ground]);
  return { host, robot, colors };
}

export function Model({ shape, lit, setLit, fail }: ModelProps) {
  const app = useApp();
  const { info, state, view, go } = app;
  const parts = useMemo(() => (shape ? belongings(info, shape) : new Map<string, never>()), [info, shape]);
  const [[model, eye], setDrawn] = useState<[Pose | undefined, Eye | undefined]>([undefined, undefined]);
  const high = !!eye && eye.above > 1;

  const of = (part: Part | undefined) => part && shape && belongsTo(parts, shape, part);
  const { host, robot, colors } = usePicture({
    point: (part) => {
      setLit(of(part)?.part ?? '');
      return of(part)?.title;
    },
    press: (part) => {
      const to = of(part)?.to;
      if (to) go(to);
    },
    drawn: (...now) => setDrawn(now),
    lost: fail,
  });
  const paintOf = useMemo(
    () => (drawn: Part) => {
      const part = shape && belongsTo(parts, shape, drawn)?.part;
      if (part !== undefined && (part === lit || (lit === 'legs' && part.startsWith('leg-')))) return 'lit';
      if (drawn.look) return drawn.look;
      return part === 'camera' || part === 'lidar' ? 'dark' : 'metal';
    },
    [parts, shape, lit],
  );
  const now = bodyUnknown(view) ? undefined : state;
  useEffect(() => {
    if (colors) robot.current?.show({ info, shape, state: now, colors, paintOf });
  }, [robot, info, shape, now, colors, paintOf]);

  return (
    <div className="modelbox">
      <div className="modelview">
        <div ref={host} />
        {!model && <p className="noscan">No data</p>}
      </div>
      {model && notes(info, model).map((note) => <p key={note}>{note}</p>)}
      <div className="two" role="group" aria-label="View of the model">
        <Button act={() => robot.current?.turn(TURN, 0)}>Rotate</Button>
        <Button act={() => robot.current?.turn(0, high ? -HALF : HALF)}>{high ? 'From the side' : 'From above'}</Button>
        <Button act={() => robot.current?.zoom(CLOSER)}>Zoom in</Button>
        <Button act={() => robot.current?.zoom(1 / CLOSER)}>Zoom out</Button>
        <Button act={() => robot.current?.reset()}>First view</Button>
      </div>
    </div>
  );
}

/** Every servo in the color of its temperature. A press chooses one, and the handle at the gripper leads the hand. */
export function ServosModel({ shape, chosen, children, fail }: ServosModelProps) {
  const app = useApp();
  const { info, state, view, go, pop } = app;
  const [controls, { limit }] = useControls();
  const model = useRef<Pose>(undefined);
  const [there, setThere] = useState(true);
  const hand = controls.hand && controls.blocked('arm-drag');
  /** why the arm goes no farther while it is led, or why it cannot be led as things were then */
  const [no, setNo] = useState({ why: '', hand });
  const { host, robot, colors } = usePicture(
    {
      point: (part) => (part?.servo === undefined ? undefined : jointTitle(info, part.servo)),
      press: (part) => {
        if (part?.servo !== undefined) go(linkOf(part.servo));
      },
      lead: ({ turn, r, z, why }, by, first) => {
        setNo({ why, hand });
        return controls.dragTo({ what: 'hand', turn, r, z }, first ? pointerOf(by) : '');
      },
      let: (by) => {
        setNo({ why: '', hand });
        controls.lift(pointerOf(by));
      },
      refused: (why) => setNo({ why, hand }),
      drawn: (drawn) => {
        model.current = drawn;
        setThere(drawn !== undefined);
      },
      lost: fail,
    },
    'var(--panel)',
  );
  // the same colors are the same function: nothing is drawn while no temperature changes
  const heats = JSON.stringify([...heatsOf(app)].map(([joint, { color }]) => [joint, color ?? 'none']));
  const paintOf = useMemo(() => {
    const paints = new Map(
      (JSON.parse(heats) as [string, string][]).map(([joint, color]) => [
        joint,
        color === 'none'
          ? ('none' as const)
          : ((color.match(/[\d.]+/g) ?? []).map((v) => Number(v) / 255) as unknown as Color),
      ]),
    );
    const hot = info.joints.some((j) => j.temperature);
    return ({ servo, look = 'metal' }: Part) => (servo !== undefined && hot && paints.get(servo)) || look;
  }, [heats, info]);
  const now = bodyUnknown(view) ? undefined : state;
  useEffect(() => {
    if (colors) robot.current?.show({ info, shape, state: now, colors, paintOf, chosen, hand, points: true });
  }, [robot, info, shape, now, colors, paintOf, chosen, hand]);

  const why = (no.hand === hand && no.why) || limit;
  return (
    <>
      <div className="stagebox">
        <div ref={host} className="scrolls" />
        {!there && <p className="noscan">No data</p>}
      </div>
      {children}
      <div className="views">
        <p role="status">{why}</p>
        <div role="group" aria-label="View of the model">
          <Button act={() => robot.current?.reset()}>Reset view</Button>
          {/* from above with the front upward, and from the robot's right with the front to the right */}
          <Button act={() => robot.current?.from(Math.PI, HALF)}>Top</Button>
          <Button act={() => robot.current?.from(-Math.PI / 2, 0)}>Side</Button>
          <Button name="Zoom in" act={() => robot.current?.zoom(CLOSER)}><Sign name="plus" /></Button>
          <Button name="Zoom out" act={() => robot.current?.zoom(1 / CLOSER)}><Sign name="minus" /></Button>
          <Button name="About the model" act={(near) =>
              pop({ near, ask: false, label: 'About the model', body: (
                <ul className="steps">
                  <li>Drag to turn the robot</li>
                  {hand !== undefined && <li>Drag the round handle to move the hand</li>}
                  {model.current && notes(info, model.current).map((note) => <li key={note}>{note}</li>)}
                </ul>
              ) })
            }>
            ?
          </Button>
        </div>
      </div>
    </>
  ); // prettier-ignore
}
