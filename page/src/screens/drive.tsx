// The one screen for walking: camera, lidar and the robot from the side; under them the controls of walking, body and arm.
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ready, slow, useApp, useFeed } from '../ui/app.ts';
import { NextStep } from '../ui/banner.tsx';
import { isWalk, wayOf } from '../ui/controls.ts';
import { deckOf } from '../ui/deck.ts';
import { ArmGroup, BodyGroup, CameraNote, Rows, type Tray, useControls, WalkGroup } from '../ui/groups.tsx';
import { DRIVING, kept } from '../ui/look.ts';
import { Seg } from '../ui/buttons.tsx';
import { Stick } from '../ui/stick.tsx';
import { AroundPicture, cameraOf, CameraPicture, healthOf, nearestTo, scannerOf } from '../ui/pictures.tsx';
import { pictureEvery } from '../ui/app.ts';
import { SidePicture } from '../ui/side.tsx';
import { speedText, tiltText, useExplain } from '../ui/values.tsx';
import { direction, SCAN } from '../robot/sensors.ts';
import { speedNow, type Way, wayOfOther } from '../robot/way.ts';
import { blind, deg, other } from '../robot/words.ts';

/** What the line in the pictures says: until when, and how far. */
function lineText([ahead, left, turn, seconds]: Way, steps: number | undefined): string {
  const [far, turned] = [Math.hypot(ahead, left) * seconds, Math.abs(deg(turn * seconds))];
  const how = [far >= 0.005 && `${far.toFixed(2)} m`, turned && `turn ${turned} deg`].filter(Boolean).join(', ');
  const when = steps ? (steps > 1 ? `${steps} steps` : '1 step') : `Next ${Number(seconds.toFixed(1))} s`;
  return `${when}: ${how || '0 m'}`;
}

type View = (typeof DRIVING.controls)[number];
/** How the controls are laid out in this window. While a finger is on a joystick nothing is taken away from under it. */
function useDeck(keys: boolean) {
  const [, { thumbs }] = useControls();
  const box = useRef<HTMLDivElement>(null);
  const held = thumbs.length > 0;
  const measure = useCallback(
    (width = innerWidth, room = innerHeight - 64) => {
      const arm = kept('armJoysticks', DRIVING.armJoysticks) === 'show';
      const finger = matchMedia('(pointer: coarse)').matches;
      const text = parseFloat(getComputedStyle(document.documentElement).fontSize) / 16;
      return deckOf({ w: innerWidth, h: innerHeight, width, room, finger, text, keys, arm });
    },
    [keys],
  );
  const [deck, setDeck] = useState(() => measure());
  useLayoutEffect(() => {
    const el = box.current;
    if (held || !el) return;
    const watch = new ResizeObserver(() => {
      setDeck((was) => {
        const now = measure(el.clientWidth, Math.min(el.clientHeight, el.parentElement?.clientHeight ?? Infinity));
        return JSON.stringify(now) === JSON.stringify(was) ? was : now;
      });
    });
    watch.observe(el);
    return () => {
      watch.disconnect();
    };
  }, [held, measure]);
  return [box, deck] as const;
}

export function Drive() {
  const app = useApp();
  const { info, view } = app;
  const [controls, { steered, steps, limit, pose: going }] = useControls();
  const [shows, setShows] = useState<View>(() => kept('controls', DRIVING.controls));
  const keys = shows === 'keyboard';
  const [box, { layout, four, swaps, body: beside, ring, small }] = useDeck(keys);
  const [opened, setTray] = useState<Tray>('');
  const ask = useExplain();
  const camera = cameraOf(info);
  const scanner = scannerOf(info);
  const video = useFeed(camera?.name, { color: 'jpeg' }, pictureEvery(view));
  const scan = useFeed(scanner?.name, SCAN, 100);
  const seeing = healthOf(video, blind(view));
  const scanning = healthOf(scan, blind(view));
  const go = ready(app);
  // the pointer is on a control: what it would do is drawn, and nothing moves
  const [pointed, setPointed] = useState('');
  const [pose, setPose] = useState('');

  // what was begun with a fresh picture, or a fresh scan, does not go on without it
  const [sees, scans] = [!camera || seeing === 'live', scanning === 'live'];
  useEffect(() => {
    controls.see(sees, scans);
    return () => {
      controls.see(true, true);
    };
  }, [controls, sees, scans]);
  // leaving the screen is letting go
  useEffect(() => () => { controls.letGoAll(); }, [controls]); // prettier-ignore

  // the arm sets out for the floor: its group lies where the floor is seen, so it gives way to the small joysticks
  const [went, setWent] = useState('');
  if (went !== going) {
    setWent(going);
    if (controls.pointsDown(info.poses[going] ?? {})) setTray('');
  }

  const near = scan.item && (scanning === 'live' || scanning === 'paused') ? nearestTo(app, scan.item) : undefined;
  const nearText =
    scanning === 'paused'
      ? 'Paused'
      : near
        ? `${near[1].toFixed(2)} m ${direction(near[0])}`
        : scanning === 'live'
          ? 'None'
          : 'No data';
  // the speed is what the robot says that it walks, and until it has said it, what was ordered
  const [mine, speed] = [view.motion?.way, speedNow(app.state)];
  const pointing = !view.motion && go && isWalk(pointed);
  const way: Way | undefined = mine
    ? [speed?.[0] ?? mine[0], speed?.[1] ?? mine[1], speed?.[2] ?? mine[2], mine[3]]
    : pointing ? wayOf(info, pointed, steps) : other(view) ? wayOfOther(app.state) : undefined; // prettier-ignore
  const wide = layout === 'wide';
  const narrow = layout === 'over' || layout === 'upright'; // only the camera is in sight, so it says what the drawing would
  const tray = go && !wide && !(beside && opened === 'body') ? opened : '';
  const arm = info.joints.some((j) => j.direct);
  const body = info.actions.includes('pose');
  const opens = { body: body && !wide && !beside, arm: arm && !wide };
  const swapped = kept('walkJoystick', DRIVING.walkJoystick) === 'right';
  // one rule for both pairs: across the floor at one side, height and turning at the other
  const pads = [
    ['left', swapped ? 'lift' : 'reach', swapped ? 'turn' : 'walk'],
    ['right', swapped ? 'reach' : 'lift', swapped ? 'walk' : 'turn'],
  ] as const;
  const [first, second] = pads.map(
    ([side, upper, lower]) =>
      go &&
      !keys && (
        <div key={side} className={`pad ${side}`}>
          {four && controls.hand && <Stick stick={upper} />}
          <Stick stick={lower} />
        </div>
      ),
  );
  const opener = (name: 'body' | 'arm', text: string) => (
    <button
      type="button"
      className={`b opener ${go ? '' : 'off'}`}
      aria-expanded={tray === name}
      aria-disabled={!go || undefined}
      onClick={() => {
        if (go) setTray(tray === name ? '' : name);
        else app.live.note(controls.whyNotHere(name === 'arm' ? 'arm-up' : 'body-up', '/drive'));
      }}
    >
      <b>{text}</b>
      <i className={`chev ${tray === name ? 'down' : 'up'}`} />
    </button>
  );
  const close = wide ? undefined : () => { setTray(''); }; // prettier-ignore
  return (
    <div className="drive" data-shows={shows} data-layout={layout} ref={box}>
      <div className="pics">
        {camera && (
          <section className="pane">
            <h2>{camera.title}</h2>
            <CameraPicture reading={video} way={way}>
              <CameraNote />
              <div className="cap">{(way?.[0] ?? 0) < 0 && <span>No rear view</span>}{narrow && limit && <span>{limit}</span>}</div>
            </CameraPicture>
          </section>
        )}
        {scanner && (
          <section className="pane aro">
            <h2>{scanner.title}</h2>
            <AroundPicture
              reading={scan}
              way={way}
              label={way && lineText(way, pointing ? steps : undefined)}
              steer={
                go && !slow(view) && sees && scans
                  ? {
                      hint: !steered,
                      on: controls.isSteering,
                      turn: (to) => controls.steer(to),
                      start: (to, by) => controls.steer(to, by),
                    }
                  : undefined
              }
            />
            <div className="facts">
              <button type="button" className="fact" onClick={(e) => { ask('lidar', e.currentTarget); }}>
                Nearest <b>{nearText}</b>
              </button>
            </div>
          </section>
        )}
        <section className="pane">
          <h2>Side view</h2>
          <SidePicture point={go ? pose : ''} />
          <div className="facts">
            <button type="button" className="fact" onClick={(e) => { ask('tilt', e.currentTarget); }}>
              Tilt <b>{tiltText(app)}</b>
            </button>
            <button type="button" className="fact" onClick={(e) => { ask('speed', e.currentTarget); }}>
              Speed <b>{speedText(app)}</b>
            </button>
          </div>
        </section>
      </div>
      <div
        className="dash"
        style={{ '--ring': `${ring}px`, '--ring2': `${small}px` } as React.CSSProperties}
        onPointerOver={(e) => { setPointed((e.target as Element).closest<HTMLElement>('[data-act]')?.dataset['act'] ?? ''); }}
        onPointerLeave={() => { setPointed(''); }}
      >
        {first}
        {go && <WalkGroup hidden={!keys} />}
        {go && body && beside && <BodyGroup />}
        <div className="mid">
          {go ? (
            <div className="trays">
              {body && !beside && <BodyGroup hidden={!wide && tray !== 'body'} close={close} />}
              {arm && <ArmGroup point={setPose} sticks={!keys && four} hidden={!wide && tray !== 'arm'} close={close} />}
            </div>
          ) : (
            <NextStep drive />
          )}
          {!(swaps && tray) && (
            <Rows>
              {opens.body && opener('body', 'Body')}
              {opens.arm && opener('arm', 'Arm')}
              <Seg
                label="Controls"
                now={shows}
                choose={(next) => {
                  controls.letGoAll();
                  localStorage.setItem('controls', next);
                  setShows(next);
                }}
                list={[{ value: 'joysticks', text: 'Joysticks' }, { value: 'keyboard', text: 'Keyboard' }]}
              />
            </Rows>
          )}
        </div>
        {second}
      </div>
    </div>
  ); // prettier-ignore
}
