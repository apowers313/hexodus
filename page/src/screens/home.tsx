// Home: what the camera sees behind everything, the map and the robot in two panels over it, and the controls of walking,
// body and arm at the bottom. They keep their place in every state of the robot.
import { type CSSProperties, type ReactNode, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { SCAN } from '../robot/sensors.ts';
import { speedNow, type Way, wayOfOther } from '../robot/way.ts';
import { blind, lost, other } from '../robot/words.ts';
import { pictureEvery, ready, useApp, useFeed } from '../ui/app.ts';
import { NextStep } from '../ui/banner.tsx';
import { Button, Seg } from '../ui/buttons.tsx';
import { isWalk, wayOf } from '../ui/controls.ts';
import { deckOf, liftOf } from '../ui/deck.ts';
import { StopButton } from '../ui/frame.tsx';
import {
  ArmGroup,
  BodyGroup,
  shortcuts,
  SpeedButton,
  SpeedNow,
  useCameraNote,
  useControls,
  WalkGroup,
} from '../ui/groups.tsx';
import { useInstall } from '../ui/install.ts';
import { DRIVING, kept } from '../ui/look.ts';
import { LidarMap, useNear } from '../ui/map.tsx';
import { PanelModelBox } from '../ui/model-box.tsx';
import { markSeen } from '../ui/mark.ts';
import { Panel, usePanels } from '../ui/panels.tsx';
import { GrabButton, GripSign, MarkTouch, PickUpSign, useEye, useTaking } from '../ui/pickup.tsx';
import { cameraOf, CameraPicture, healthOf, scannerOf } from '../ui/pictures.tsx';
import { Posture } from '../ui/posture.tsx';
import { Stick } from '../ui/stick.tsx';
import { ToolSign } from '../ui/signs.tsx';
import { Recorders, useRecorders, VideoLength } from '../ui/video.tsx';
import './home.css';

type Shows = (typeof DRIVING.controls)[number];
/** How the controls are laid out in this window. While a finger is on a joystick nothing is taken away from under it. */
function useDeck() {
  const [, { thumbs }] = useControls();
  const box = useRef<HTMLDivElement>(null);
  const held = thumbs.length > 0;
  const measure = useCallback((room = innerHeight - 48) => {
    const arm = kept('armJoysticks', DRIVING.armJoysticks) === 'show';
    const finger = matchMedia('(pointer: coarse)').matches;
    const text = parseFloat(getComputedStyle(document.documentElement).fontSize) / 16;
    return deckOf({ w: innerWidth, h: innerHeight, room, finger, text, arm });
  }, []);
  const [deck, setDeck] = useState(() => measure());
  useLayoutEffect(() => {
    const main = box.current?.parentElement;
    if (held || !main) return;
    const watch = new ResizeObserver(() => {
      setDeck((was) => {
        const now = measure(main.clientHeight);
        return JSON.stringify(now) === JSON.stringify(was) ? was : now;
      });
    });
    watch.observe(main);
    return () => watch.disconnect();
  }, [held, measure]);
  return [box, deck] as const;
}

/** Behind the three dots: what is needed seldom, and what the row has no room for. */
function More({ keys, show, few, groups }: { keys: boolean; show: (next: Shows) => void; few: boolean; groups: ReactNode }) {
  // prettier-ignore
  const { info, pop } = useApp();
  const recorders = useRecorders();
  const install = useInstall();
  const camera = cameraOf(info) !== undefined;
  const walks = !info.replay && info.actions.includes('walk');
  // an iPhone has no full screen, and on an iPad a swipe down ends it, which is how the arm is moved
  const full = document.fullscreenEnabled && !/iPad|iPhone|Macintosh.*Mobile/.test(navigator.userAgent);
  const whole = () =>
    void (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen()).catch(
      () => undefined,
    );
  const line = (name: string, act: () => void) => (
    <button type="button" className="line" key={name} onClick={() => { pop(null); act(); }}>
      <span>{name}</span>
    </button>
  );
  return (
    <div className="more">
      {walks && (
        <div className="choice">
          <span>Controls</span>
          <Seg label="Controls" now={keys ? 'keyboard' : 'joysticks'} choose={(next) => { pop(null); show(next); }}
            list={[{ value: 'joysticks', text: 'Joysticks' }, { value: 'keyboard', text: 'Keyboard' }]} />
        </div>
      )}
      {camera && (
        <div className="choice">
          <span>Video length</span>
          <VideoLength />
        </div>
      )}
      {walks && (
        <div className="choice">
          <span>Speed now</span>
          <b><SpeedNow keys={keys} /></b>
        </div>
      )}
      <div className="lines">
        {groups}
        {few && camera && recorders.map(({ name, act, why }) => !why && line(name, act))}
        {!info.replay && (
          <button type="button" className="line" onClick={() => pop(shortcuts(info))}>
            <span>Keyboard shortcuts</span>
            <i className="chev" />
          </button>
        )}
        {install && line('Install app', install)}
        {full && line(document.fullscreenElement ? 'Leave full screen' : 'Full screen', whole)}
      </div>
    </div>
  );
} // prettier-ignore

export function Home() {
  const app = useApp();
  const { info, view, live, state } = app;
  const [controls, { steps, limit, dragging, focus, pose: going }] = useControls();
  const [shows, setShows] = useState<Shows>(() => kept('controls', DRIVING.controls));
  const keys = shows === 'keyboard';
  const [box, { layout, four, ring, small }] = useDeck();
  const [opened, setTray] = useState<'' | 'body' | 'arm'>('');
  const [camera, scanner] = [cameraOf(info), scannerOf(info)];
  const video = useFeed(camera?.name, { color: 'jpeg' }, pictureEvery(view));
  // one of them may be barred alone: a warm servo ends walking, and the body and the arm go on
  const can = { walk: ready(app), body: ready(app, 'pose'), arm: ready(app, 'joints') };
  const go = can.walk || can.body || can.arm;
  const tall = layout === 'upright';
  const tray = opened && can[opened] ? opened : '';
  // the arm sets out for the floor: on a phone its panel lies where the floor is seen, so it gives way to the small joysticks
  const [went, setWent] = useState('');
  if (went !== going) {
    setWent(going);
    if (layout !== 'over' && controls.pointsDown(info.poses[going] ?? {})) setTray('');
  }
  const { view: taking } = useTaking();
  const [took, setTook] = useState(taking);
  if (took !== taking) {
    setTook(taking);
    if (taking) setTray(''); // the floor is what is looked at now
  }
  const has = { map: scanner !== undefined, robot: app.shape !== undefined };
  const panels = usePanels(box, (['map', 'robot'] as const).filter((name) => has[name]), tall, taking || (layout === 'low' && tray !== '')); // prettier-ignore
  const mapOpen = panels.places?.panels.map !== undefined;
  const pace = mapOpen ? 100 : 500; // of the closed map only the nearest thing is told
  const scan = useFeed(scanner?.name, SCAN, pace);
  const near = useNear(scan, pace);
  const seeing = healthOf(video, blind(view));
  const picture = video.item?.parts.get('color')?.part;
  const eye = useEye(picture?.lens, camera?.frame);
  const mark = taking && seeing === 'live' && eye ? markSeen(eye) : undefined;
  // What was begun with a fresh picture, or a fresh scan, does not go on without it. Told after every drawing and not only
  // when it changed: age is read while drawing, and React may throw such a drawing away but remember that it was told.
  const [sees, scans] = [!camera || seeing === 'live', healthOf(scan, blind(view), pace) === 'live'];
  useEffect(() => controls.see(sees, scans));
  useEffect(() => {
    controls.take.sees(camera && picture?.lens && { frame: camera.frame, lens: picture.lens, high: picture.height ?? 400 });
  }); // prettier-ignore
  useEffect(() => () => controls.see(true, true), [controls]);
  // leaving the screen is letting go
  useEffect(() => () => controls.letGoAll(), [controls]);
  useEffect(() => {
    document.documentElement.classList.toggle('nokeys', !focus);
  }, [focus]);

  // the pointer is on a control: what it would do is drawn, and nothing moves
  const [pointed, setPointed] = useState('');
  // the speed is what the robot says that it walks, and until it has said it, what was ordered
  const [mine, speed] = [view.motion?.way, speedNow(state)];
  const pointing = !view.motion && can.walk && isWalk(pointed);
  const way: Way | undefined = mine
    ? [speed?.[0] ?? mine[0], speed?.[1] ?? mine[1], speed?.[2] ?? mine[2], mine[3]]
    : pointing ? wayOf(info, pointed, steps) : other(view) ? wayOfOther(state) : undefined; // prettier-ignore

  const cameraNote = useCameraNote();
  const note =
    (dragging !== 'hand' && dragging !== 'line' && limit) ||
    // upright an open panel leaves the picture too low for a note with a button
    (seeing === 'live' && !taking && !(tall && tray) && (cameraNote ?? ((way?.[0] ?? 0) < 0 && 'No rear view'))) ||
    (keys && !focus && 'Click here to use the keys');

  // The next step never reaches under the line: in a window too short for it, the button that also stands on the line goes,
  // then the text beside a button, then all of a stop, for Details has it too, and then it scrolls. The short notes stand under what the panels reach to, where no control ever is.
  const foot = useRef<HTMLDivElement>(null);
  const { places } = panels;
  useLayoutEffect(() => {
    const el = foot.current;
    const sight = box.current?.querySelector('.sight')?.getBoundingClientRect();
    const robot = box.current?.closest('.robot')?.getBoundingClientRect();
    if (!el || !sight || !robot || !places) return;
    const most = Math.max(0, el.getBoundingClientRect().bottom - sight.top - 6);
    el.classList.remove('tight', 'bare', 'gone');
    for (const less of ['tight', 'bare', 'gone']) if (el.scrollHeight > most) el.classList.add(less);
    el.style.maxHeight = `${most}px`;
    const said = box.current?.querySelector<HTMLElement>('.vnote');
    const { top, left, width, low } = places.note;
    const under = said && !tall ? said.offsetHeight + 6 : 0;
    const root = document.documentElement.style;
    const picture = Math.min(sight.height, sight.width / 1.6);
    // what the picture has to say while it is not live stands in what is free of it
    const cam = box.current?.querySelector('.cam')?.getBoundingClientRect();
    const rows = el.parentElement?.getBoundingClientRect().top ?? 0;
    root.setProperty('--free-top', `${Math.max(0, sight.top - (cam?.top ?? 0))}px`);
    root.setProperty('--free-foot', `${Math.max(0, (cam?.bottom ?? 0) - (el.offsetHeight ? el.getBoundingClientRect().top : rows))}px`);
    root.setProperty('--note-top', `${sight.top - robot.top + (tall ? Math.max(sight.height - picture + 8, low) : top + under)}px`);
    root.setProperty('--note-left', `${left}px`);
    root.setProperty('--note-width', `${width}px`);
  }); // prettier-ignore

  // while the lines show where the jaws come down, the picture ends above the row or the open panel. Upright it does anyway.
  // On a phone held sideways it goes up so far that an open panel leaves its middle free
  useLayoutEffect(() => {
    const el = box.current;
    const sight = el?.querySelector('.sight')?.getBoundingClientRect();
    if (!el || !sight) return;
    const over = [...el.querySelectorAll('.trays > .group, .rows')].map((e) => e.getBoundingClientRect()).filter((r) => r.width);
    const robot = el.closest('.robot')?.getBoundingClientRect();
    const open = el.querySelector('.trays > .group:not([hidden])')?.getBoundingClientRect();
    const up = tall || taking ? 0 : el.querySelector('[data-path=jaws]') ? liftOf(sight, over)
      : open && robot && layout === 'low' ? Math.max(0, robot.top + robot.height / 2 + 24 - open.top) : 0;
    el.style.setProperty('--lift', `${up}px`);
    const rows = el.querySelector('.rows')?.getBoundingClientRect();
    el.style.setProperty('--pic-top', `${sight.top - (robot?.top ?? 0)}px`);
    el.style.setProperty('--pic-foot', `${tall || !rows ? 0 : sight.bottom - rows.top + 6}px`);
    // one row at every width: first body and arm go behind the three dots, then photo and video. The held button needs more
    const tools = el.querySelector<HTMLElement>('.tools');
    let [from, to] = [8, innerWidth - 8]; // between what stands in the bottom corners
    for (const e of tall ? [] : el.querySelectorAll('.pad .stick, .dash > .group')) {
      const r = e.getBoundingClientRect();
      if (!r.width) continue;
      if (r.left < innerWidth / 2) from = Math.max(from, r.right + 8);
      else to = Math.min(to, r.left - 8);
    }
    for (let tight = 0; tools && tight <= 3; tight++) {
      tools.dataset['tight'] = String(tight);
      const all = [...tools.children].filter((e) => e.getClientRects().length).map((e) => e.getBoundingClientRect());
      if ((all.at(-1)?.right ?? 0) - (all[0]?.left ?? 0) <= to - from) break;
    }
  }); // prettier-ignore

  const moves = !info.replay; // a recording is only looked at
  const body = moves && info.actions.includes('pose');
  const arm = moves && info.joints.some((j) => j.direct);
  const walks = moves && info.actions.includes('walk');
  const swapped = kept('walkJoystick', DRIVING.walkJoystick) === 'right';
  // one rule for both pairs: across the floor at one side, height and turning at the other
  const [first, second] = (
    [
      ['left', swapped ? 'lift' : 'reach', swapped ? 'turn' : 'walk'],
      ['right', swapped ? 'reach' : 'lift', swapped ? 'walk' : 'turn'],
    ] as const
  ).map(
    ([side, upper, lower]) =>
      !keys && (
        <div key={side} className={`pad ${side}`}>
          {four && moves && controls.hand && <Stick stick={upper} />}
          {walks && <Stick stick={lower} />}
        </div>
      ),
  );
  const opener = (name: 'body' | 'arm', text: string, line = false) => {
    const why = can[name] ? '' : controls.whyNotHere(`${name}-up`, '/');
    const act = () => { app.pop(null); setTray(tray === name ? '' : name); };
    if (!line)
      return <Button look="tool" name={text} open={tray === name} why={why} act={act}><ToolSign name={name} /></Button>;
    return (
      <button type="button" className={`line ${why ? 'off' : ''}`} aria-disabled={why !== '' || undefined} onClick={why ? () => { live.note(why); } : act}>
        <span>{text}</span>
      </button>
    );
  }; // prettier-ignore
  const close = () => setTray('');
  const show = (next: Shows) => {
    controls.letGoAll();
    controls.choose({ speed: 'Slow' }); // the choice is for the keys, and a joystick has no sign that shows it
    localStorage.setItem('controls', next);
    setShows(next);
  };
  const old = lost(view);
  const age = old ? `${live.silence} s ago` : '';
  const shared = { age, panels };
  return (
    <div className={`home ${taking ? 'taking' : ''}`} data-shows={shows} data-layout={layout} ref={box}>
      {camera && <CameraPicture reading={video} way={way} mark={mark} />}
      <div className="sight">
        {mark && eye && <MarkTouch eye={eye} mark={mark} size={[picture?.width ?? 640, picture?.height ?? 400]} />}
        {note && (
          <div className="vnote" style={{ ...(!tall && { top: places?.note.top }), ...((!tall || places?.note.between) && { left: places?.note.left, maxWidth: places?.note.width }) }}>
            {typeof note === 'string' ? <span>{note}</span> : note}
          </div>
        )}
        {has.map && (
          <Panel name="map" title="Map" what="map" chip={near && !old ? `Map ${near.text}` : 'Map'} said={old ? undefined : near?.said} {...shared}>
            {() => (
              <div className="pbody">
                <LidarMap reading={scan} every={pace} old={old} way={way}
                  steer={walks ? {
                    why: controls.blocked('walk-drag') || (scans ? '' : 'Lidar paused'),
                    on: controls.isSteering,
                    turn: (to) => controls.steer(to),
                    start: (to, by) => controls.steer(to, by),
                  } : undefined} />
              </div>
            )}
          </Panel>
        )}
        {has.robot && (
          <Panel name="robot" title="Robot" what="robot model" chip="Robot" link={{ text: 'Open', act: () => app.go('/robot') }} {...shared}>
            {(width) => <PanelModelBox leads={moves && width >= 200} old={old} />}
          </Panel>
        )}
      </div>
      <div className={`dash ${go ? '' : 'waits'}`} style={{ '--ring': `${ring}px`, '--ring2': `${small}px` } as CSSProperties}
        onPointerOver={(e) => setPointed((e.target as Element).closest<HTMLElement>('[data-act]')?.dataset['act'] ?? '')}
        onPointerLeave={() => setPointed('')}>
        {first}
        {walks && <WalkGroup hidden={!keys} corner={keys} />}
        <div className="mid">
          <div className="trays">
            {body && <BodyGroup hidden={tray !== 'body'} close={close} />}
            {arm && <ArmGroup hidden={tray !== 'arm'} close={close} />}
          </div>
          <div className="rows">
            <div className="foot" ref={foot}>{!tray && <NextStep />}</div>
            <div className="tools">
              {moves && info.actions.includes('stand') && <Posture look="tool" />}
              {walks && keys && <SpeedButton />}
              {moves && <GripSign />}
              {moves && camera && controls.hand && <PickUpSign />}
              {taking && <GrabButton />}
              {camera && <span className="shots"><Recorders /></span>}
              <span className="groups">{body && opener('body', 'Body')}{arm && opener('arm', 'Arm and gripper')}</span>
              <Button look="tool" name="More" act={(near) => {
                const tight = Number(near.parentElement?.dataset['tight']);
                const groups = tight > 0 && <>{body && opener('body', 'Body', true)}{arm && opener('arm', 'Arm and gripper', true)}</>;
                app.pop({ near, ask: false, label: 'More', body: <More keys={keys} show={show} few={tight > 1} groups={groups} /> });
              }}>
                <ToolSign name="more" />
              </Button>
            </div>
          </div>
        </div>
        {second}
        {tall && moves && <StopButton second />}
      </div>
    </div>
  ); // prettier-ignore
}
