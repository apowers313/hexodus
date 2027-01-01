// The three groups of controls, for walking, the body and the arm, and what belongs to them. The buttons carry only their
// mark: press.ts finds them by it, for the mouse and for their key.
import { type ReactNode, useEffect, useRef, useSyncExternalStore } from 'react';
import { landing, looksAside } from '../robot/hand.ts';
import { floorInView, lookDown, measured, poseNow, poseTitle } from '../robot/moves.ts';
import type { RobotInfo } from '../contract/http.ts';
import { speedNow } from '../robot/way.ts';
import { bodyUnknown, deg } from '../robot/words.ts';
import { type Action, ready, slow, useApp } from './app.ts';
import { Button, Seg } from './buttons.tsx';
import { ACTS, digitOf, GOES, goPose, isWalk, pointerOf, SHARE, type Speed } from './controls.ts';
import { Posture } from './posture.tsx';
import { ActSign, Sign } from './signs.tsx';
import { Table } from './table.tsx';

export function useControls() {
  const { controls } = useApp();
  return [controls, useSyncExternalStore(controls.subscribe, controls.get)] as const;
}
const ARROWS: Record<string, string> = { ArrowUp: 'Up arrow', ArrowDown: 'Down arrow', ArrowLeft: 'Left arrow', ArrowRight: 'Right arrow' }; // prettier-ignore
const capOf = (key: string) => ARROWS[key] ?? (key.length > 1 ? key : key.toUpperCase());
const Key = ({ name }: { name: string }) =>
  ARROWS[name] ? (
    <kbd aria-label={ARROWS[name]}>
      <svg viewBox="0 0 12 12" aria-hidden="true">
        <path
          d="M6 10.5V2M2.5 5.5L6 2l3.5 3.5"
          transform={`rotate(${{ ArrowUp: 0, ArrowRight: 90, ArrowDown: 180, ArrowLeft: 270 }[name] ?? 0} 6 6)`}
        />
      </svg>
    </kbd>
  ) : (
    <kbd>{name.toUpperCase()}</kbd>
  );

/** Moves while it is pressed, by the mouse or by its key. */
export function Act({
  id,
  word,
  hidden,
  children,
}: {
  id: string;
  word?: string;
  hidden?: boolean;
  children?: ReactNode;
}) {
  // prettier-ignore
  const app = useApp();
  const [controls, shown] = useControls();
  const act = controls.act(id);
  if (!act) return null;
  const on = shown.on.includes(id);
  const can = ready(app, actionOf(id)) && !slow(app.view);
  const off = !on && (!can || controls.why(id) !== '');
  const key = act.key.length > 1 ? act.key : act.key.toUpperCase();
  return (
    <button
      type="button"
      className={`mv ${on ? 'pressed' : ''} ${off ? 'off' : ''}`}
      aria-label={act.name}
      title={act.name}
      aria-keyshortcuts={key || undefined}
      aria-disabled={off || undefined}
      data-act={id}
      hidden={hidden}
    >
      {act.key && <Key name={act.key} />}
      {children ?? <ActSign id={id} />}
      {word && <small>{word}</small>}
    </button>
  );
}
const actionOf = (id: string): Action => (isWalk(id) ? 'walk' : id.startsWith('body') ? 'pose' : 'joints');

/** Goes to its end by itself after one press; while it does, the same button cancels it. */
export function Go({ id, name, keyName, here }: { id: string; name: string; keyName: string; here?: boolean }) {
  const app = useApp();
  const [controls, shown] = useControls();
  const on = shown.on.includes(id);
  const can = ready(app, actionOf(id)) && !slow(app.view);
  const off = !on && (!can || (!id.startsWith('go-') && controls.why(id) !== ''));
  return (
    <button
      type="button"
      className={`b go ${on ? 'going' : ''} ${here && !on ? 'here' : ''} ${off ? 'off' : ''}`}
      aria-label={on ? `Cancel ${name}` : name}
      aria-keyshortcuts={keyName ? keyName.toUpperCase() : undefined}
      aria-disabled={off || undefined}
      aria-current={here && !on ? 'true' : undefined}
      data-go={id}
    >
      {keyName && <Key name={keyName} />}
      <b>{on ? 'Cancel' : name}</b>
    </button>
  );
}
interface Card {
  /** not on the screen now. It stays in the page, because a key works where its button is. */
  hidden?: boolean;
  /** it was opened by a button, and this closes it */
  close?: () => void;
}
function Group({
  name,
  facts,
  hidden,
  close,
  children,
}: { name: string; facts: ReactNode; children: ReactNode } & Card) {
  // prettier-ignore
  return (
    <section className="group" aria-label={name} hidden={hidden}>
      <header>
        <h2>{name}</h2>
        {facts}
      </header>
      {close && (
        <button type="button" className="shut" aria-label={`Close ${name.toLowerCase()}`} onClick={close}>
          <Sign name="cross" />
        </button>
      )}
      {children}
    </section>
  );
}
const Fact = ({ name = '', value, unit }: { name?: string; value: ReactNode; unit?: string }) => (
  <span className="lbl">
    {name} <b>{value}</b> {unit}
  </span>
);

export function WalkGroup({ hidden }: Card) {
  const [controls, { run, steps }] = useControls();
  return (
    <Group name="Walk" hidden={hidden} facts={<span className="lbl">{run ? `Step ${run.step} of ${run.steps}` : 'Steps per tap'}</span>}>
      <div className="pertap">
        {run ? (
          <div className="runbox">
            <Button act={() => { controls.cancelRun(); }}>Cancel</Button>
          </div>
        ) : (
          <Seg label="Steps per tap" now={steps} choose={(n) => { controls.choose({ steps: n }); }} list={[1, 3, 10].map((n) => ({ value: n, text: String(n) }))} />
        )}
      </div>
      <div className="g3">
        {['turn-left', 'forward', 'turn-right', 'left', 'back', 'right'].map((way) => (
          <Act key={way} id={`walk-${way}`} />
        ))}
      </div>
    </Group>
  ); // prettier-ignore
}

export function BodyGroup({ hidden, close }: Card) {
  const { info, view } = useApp();
  const [controls] = useControls();
  const { height, roll, pitch } = info.pose_limits;
  const at = bodyUnknown(view) ? undefined : controls.bodyNow();
  return (
    <Group
      name="Body"
      hidden={hidden}
      close={close}
      facts={
        <>
          <Fact name="Height" value={at ? Math.round(at.height * 1000) : '-'} unit="mm" />
          <Fact name="Tilt" value={at ? Math.abs(deg(Math.hypot(at.roll, at.pitch))) : '-'} unit="deg" />
        </>
      }
    >
      <div className="g4">
        {height ? <Act id="body-up" word="Raise" /> : <i />}
        <i />
        {pitch ? <Act id="body-forward" word="Tilt forward" /> : <i />}
        {(roll ?? pitch) ? <Go id="body-level" name="Level" keyName={GOES['body-level'] ?? ''} /> : <i />}
        {height ? <Act id="body-down" word="Lower" /> : <i />}
        {roll ? <Act id="body-left" word="Tilt left" /> : <i />}
        {pitch ? <Act id="body-back" word="Tilt back" /> : <i />}
        {roll && <Act id="body-right" word="Tilt right" />}
      </div>
    </Group>
  );
}

/** `point`: a position that the pointer is on, to be drawn before anybody goes there. `sticks`: two joysticks move the arm. */
export function ArmGroup({ point, sticks, hidden, close }: { point: (pose: string) => void; sticks?: boolean } & Card) {
  const { info, state, view } = useApp();
  const [controls, shown] = useControls();
  const grip = info.joints.find((j) => j.direct && j.opening);
  const [closed, open] = grip?.opening ?? [0, 1];
  const at = grip && controls.armNow()?.[grip.name];
  const here = poseNow(info, state);
  const facts =
    bodyUnknown(view) || at === undefined ? (
      <Fact name="Gripper" value="-" />
    ) : state?.gripped ? (
      <span className="lbl">Holding. Press N to open</span>
    ) : shown.on.includes('grip-close') ? (
      <span className="lbl">Closing. Press N to open</span>
    ) : (
      <Fact name="Gripper" value={`${Math.round((100 * (at - closed)) / (open - closed))}%`} unit="open" />
    );
  const opens = grip && <Go id="grip-open" name="Open gripper" keyName="n" />;
  const closes = grip && <Go id="grip-close" name="Close gripper" keyName="m" />;
  const arm = (id: string, word: string) => <Act id={`arm-${id}`} word={word} hidden={sticks} />;
  return (
    <Group name="Arm" hidden={hidden} close={close} facts={grip && facts}>
      {controls.hand ? (
        <div className="g6">
          <Act id="arm-tilt-up" word="Tilt up" />
          {sticks && <Act id="arm-tilt-down" word="Tilt down" />}
          {arm('up', 'Up')}
          <Act id="arm-roll-left" word="Wrist left" />
          {arm('out', 'Out')}
          <Act id="arm-roll-right" word="Wrist right" />
          {opens}
          {!sticks && <Act id="arm-tilt-down" word="Tilt down" />}
          {arm('down', 'Down')}
          {arm('left', 'Left')}
          {arm('in', 'In')}
          {arm('right', 'Right')}
          {closes}
        </div>
      ) : (
        <div className="goes">
          {opens}
          {closes}
        </div>
      )}
      <div className="goes">
        {Object.keys(info.poses).map((pose) => (
          <span key={pose} onPointerEnter={() => { point(pose); }} onPointerLeave={() => { point(''); }}
            onFocus={() => { point(pose); }} onBlur={() => { point(''); }}>
            <Go id={goPose(pose)} name={poseTitle(info, pose)} keyName={digitOf(info, pose)} here={here === pose} />
          </span>
        ))}
      </div>
    </Group>
  ); // prettier-ignore
}

const SPEEDS = ['Slow', 'Normal', 'Fast'] as const;
/** A slider with three stops. One is chosen by a tap on it, or by dragging the knob; a finger that only lands sets nothing. */
function SpeedSlider() {
  const { info, state, view } = useApp();
  const [controls, { speed, chosen }] = useControls();
  const box = useRef<HTMLDivElement>(null);
  const finger = useRef('');
  const choose = (speed: Speed | undefined) => {
    if (speed) controls.choose({ speed });
  };
  const [ahead = 0, left = 0] = speedNow(state) ?? view.motion?.way ?? [];
  const cm = (v: number) => (Math.round(v * 1000 + 1e-6) / 10).toFixed(1);
  const waits = SHARE[chosen] > SHARE[speed];
  return (
    <div className="speed" role="group" aria-label="Speed" ref={box}>
      {SPEEDS.map((stop) => (
        <button type="button" key={stop} aria-pressed={stop === chosen} onClick={() => { choose(stop); }}>
          {stop}
        </button>
      ))}
      <i
        className="knob"
        style={{ left: `calc(${((SPEEDS.indexOf(chosen) + 0.5) * 100) / 3}% - 7px)` }}
        onPointerDown={(e) => {
          if (e.button || finger.current) return;
          e.currentTarget.setPointerCapture(e.pointerId);
          finger.current = pointerOf(e);
        }}
        onPointerMove={(e) => {
          if (!box.current || finger.current !== pointerOf(e)) return;
          const { left, width } = box.current.getBoundingClientRect();
          choose(SPEEDS[Math.max(0, Math.min(2, Math.floor((3 * (e.clientX - left)) / width)))]);
        }}
        onLostPointerCapture={() => { finger.current = ''; }}
      />
      <small>
        {waits ? `${chosen} from the next push` : `${cm(Math.hypot(ahead, left))} of ${cm(SHARE[speed] * (info.max_speed?.[0] ?? 0))} cm/s`}
      </small>
    </div>
  ); // prettier-ignore
}

export type Tray = '' | 'body' | 'arm';
/** What holds for every group, in two rows: lying or standing, the speed, and on Drive which controls are shown. */
export function Rows({ children }: { children?: ReactNode }) {
  const app = useApp();
  const [, { focus }] = useControls();
  useEffect(() => {
    document.documentElement.classList.toggle('nokeys', !focus);
  }, [focus]);
  return (
    <div className="rows">
      <div>
        <Posture />
        <SpeedSlider />
      </div>
      <div>
        {children}
        <button type="button" className="b" aria-label="Keyboard shortcuts" title="Keyboard shortcuts" aria-keyshortcuts="?"
          onClick={() => { app.pop(shortcuts(app.info)); }}>
          <b>?</b>
        </button>
        {!focus && <p>Click here to use the keys</p>}
      </div>
    </div>
  ); // prettier-ignore
}

/** Four tables of key and action. Keys that belong together share a row. */
export function shortcuts(info: RobotInfo) {
  const one = (id: string): [string, string] => [capOf(ACTS[id]?.key ?? ''), ACTS[id]?.name ?? ''];
  const two = (a: string, b: string, says: string): [string, string] => [`${one(a)[0]} / ${one(b)[0]}`, says];
  const groups: [string, [key: string, action: string][]][] = [
    ['Walk', Object.keys(ACTS).filter(isWalk).map(one)],
    [
      'Body',
      [
        two('body-up', 'body-down', 'Raise / lower'),
        two('body-forward', 'body-back', 'Tilt forward / back'),
        two('body-left', 'body-right', 'Tilt left / right'),
        ['X', 'Level'],
      ],
    ],
    [
      'Arm and gripper',
      [
        two('arm-tilt-up', 'arm-tilt-down', 'Tilt hand and camera up / down'),
        two('arm-up', 'arm-down', 'Hand up / down'),
        two('arm-out', 'arm-in', 'Hand out / in'),
        two('arm-left', 'arm-right', 'Turn arm left / right'),
        two('arm-roll-left', 'arm-roll-right', 'Turn wrist left / right'),
        ['N / M', 'Open / close gripper'],
        ...Object.keys(info.poses).map((pose): [string, string] => [digitOf(info, pose), poseTitle(info, pose)]),
      ],
    ],
    [
      'Stop and speed',
      [
        ['Esc', 'STOP'],
        ['Space', 'STOP while it moves or another has control'],
        ['Shift', 'Fast while held'],
        ['?', 'Keyboard shortcuts'],
      ],
    ],
  ];
  return {
    near: null,
    ask: false,
    label: 'Keyboard shortcuts',
    body: (
      <>
        <h2>Keyboard shortcuts</h2>
        <div className="shortcuts">
          {groups.map(([name, rows]) => (
            <section key={name}>
              <h2>{name}</h2>
              <Table
                label={name}
                keyOf={([, action]) => action}
                rows={rows}
                columns={[
                  { head: 'Key', of: ([keys]) => keys.split(' / ').map((key, i) => <span key={key}>{i > 0 && ' / '}<kbd>{key}</kbd></span>) },
                  { head: 'Action', of: ([, action]) => action },
                ]}
              />
            </section>
          ))}
        </div>
      </>
    ),
  }; // prettier-ignore
}

/** Where the camera looks, when it is not where the robot walks. */
export function CameraNote() {
  const { info, shape, state, controls } = useApp();
  if (!shape) return null;
  const angles = measured(info, state);
  const body = controls.standsNow();
  const aside = Math.round(looksAside(info, shape, angles) ?? 0);
  const turned = Math.abs(aside) > 15;
  if (!turned && floorInView(info, shape, angles) !== undefined) return null;
  // over the floor, to take something from it, nobody looks for the way ahead: the note would lie on the thing
  if (!turned && controls.hand && body && landing(controls.hand, info, shape, angles, body).length) return null;
  const pose = lookDown(info, shape, angles);
  return (
    <div className="look">
      <span>
        {turned ? `Camera looks ${Math.abs(aside)} deg ${aside > 0 ? 'left' : 'right'}` : 'The way ahead is not in the picture'}
      </span>
      {turned && (
        <span className="wayon">
          <svg viewBox="0 0 24 24" aria-hidden="true" style={{ rotate: `${aside}deg` }}>
            <path d="M12 3L21 13H15.5V21H8.5V13H3Z" fill="currentColor" />
          </svg>
          <i>forward is this way</i>
        </span>
      )}
      {pose !== undefined && poseNow(info, state) !== pose && <Go id={goPose(pose)} name={poseTitle(info, pose)} keyName={digitOf(info, pose)} />}
    </div>
  ); // prettier-ignore
}
